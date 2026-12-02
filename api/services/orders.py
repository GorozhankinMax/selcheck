from api.db.models import *
from .common import *
from .inventory import stock, move, fifo


def status(db, user, o, value):
    before = o.internal_status
    o.internal_status = value
    db.add(OrderHistory(order_id=o.id, status=value, actor_id=user.id))
    audit(db, user, "orders", o.id, "Статус", {"status": before}, {"status": value})


def create(db, user, p, source="manual"):
    account = get(db, Account, integer(p["account_id"], 1))
    if source == "manual" and account.marketplace != "avito":
        fail("Заказы маркетплейсов создаются через адаптер")
    ext = p.get("external_order_id")
    if ext:
        existing = rows(db, Order, account_id=account.id, external_order_id=ext)
        if existing:
            return {"id": existing[0].id, "duplicate": True}
    if not p.get("items"):
        fail("Добавьте товар")
    total = 0
    normalized = []
    seen = set()
    for i in p["items"]:
        pid = integer(i["product_id"], 1)
        product = get(db, Product, pid)
        if not product.active:
            fail("Товар архивирован")
        if pid in seen:
            fail("Объедините одинаковые товары в одну позицию")
        seen.add(pid)
        qty = integer(i["quantity"], 1)
        price = money(i["price"])
        if stock(db, pid)["available"] < qty:
            fail("Недостаточно доступного товара: " + product.name)
        total += price * qty
        normalized.append((pid, qty, price))
    o = Order(
        account_id=account.id,
        external_order_id=ext,
        ordered_at=stamp(p.get("date")),
        original_minor=total,
        sync_source=source,
        external_status=p.get("external_status"),
        external_created_at=stamp(p.get("date")) if source != "manual" else None,
        last_synced_at=stamp() if source != "manual" else None,
    )
    db.add(o)
    db.flush()
    for pid, qty, price in normalized:
        db.add(
            OrderItem(order_id=o.id, product_id=pid, quantity=qty, price_minor=price)
        )
        move(db, user, pid, "RESERVED", qty, "RESERVE", order=o.id)
    status(db, user, o, "RESERVED")
    audit(db, user, "orders", o.id, "Создан заказ", after=p)
    return {"id": o.id}


def ship_one(db, user, o):
    if o.internal_status == "DELIVERY":
        return
    if o.internal_status != "RESERVED":
        fail("Заказ не ожидает отправки")
    for i in rows(db, OrderItem, order_id=o.id):
        for b, n in fifo(db, i.product_id, i.quantity):
            db.add(Allocation(order_item_id=i.id, batch_id=b.id, quantity=n))
            move(db, user, i.product_id, "OWN_WAREHOUSE", -n, "SHIP", b.id, o.id)
            move(db, user, i.product_id, "CUSTOMER_DELIVERY", n, "SHIP", b.id, o.id)
        move(db, user, i.product_id, "RESERVED", -i.quantity, "RELEASE", order=o.id)
    o.shipped_at = stamp()
    status(db, user, o, "DELIVERY")
    db.flush()


def ship(db, user, p):
    ids = sorted(set(integer(x, 1) for x in p["ids"]))
    if not ids:
        fail("Выберите заказы")
    for id in ids:
        ship_one(db, user, get(db, Order, id))
    return {"ids": ids}


def allocations(db, o):
    return [
        (i, a, get(db, Batch, a.batch_id))
        for i in rows(db, OrderItem, order_id=o.id)
        for a in rows(db, Allocation, order_item_id=i.id)
    ]


def buy(db, user, p):
    from .finance import automatic_receipt, receive_avito_buyout
    o = get(db, Order, p["id"])
    if o.internal_status not in ["DELIVERY", "BOUGHT"]:
        fail("Сначала отметьте отправку")
    before = serialize(o)
    amount = money(p["actual"])
    date = stamp(p.get("date") or o.bought_at)
    if date < stamp(o.ordered_at):
        fail("Выкуп не может быть раньше заказа")
    if (
        o.internal_status == "BOUGHT"
        and rows(db, PayoutOrder, order_id=o.id)
        and amount != o.actual_minor
        and not automatic_receipt(db, o)
    ):
        fail("У заказа уже есть выплата. Исправьте выплату административной операцией")
    if o.internal_status == "DELIVERY":
        for i, a, b in allocations(db, o):
            move(
                db,
                user,
                i.product_id,
                "CUSTOMER_DELIVERY",
                -a.quantity,
                "BUY",
                b.id,
                o.id,
            )
    o.actual_minor = amount
    o.bought_at = date
    if "tax_base" in p:
        o.tax_base_minor = (
            money(p["tax_base"]) if p["tax_base"] not in (None, "") else None
        )
    o.finance_final = get(db, Account, o.account_id).marketplace == "avito" or bool(p.get("finance_final", False))
    status(db, user, o, "BOUGHT")
    receive_avito_buyout(db, user, o)
    audit(db, user, "orders", o.id, "Фактический выкуп", before, serialize(o))
    return {"id": o.id}


def cancel(db, user, p):
    o = get(db, Order, p["id"])
    if o.internal_status == "CANCELLED":
        return {"id": o.id}
    if o.internal_status not in ["RESERVED", "DELIVERY"]:
        fail("Для выкупленного заказа оформите возврат")
    if o.internal_status == "RESERVED":
        for i in rows(db, OrderItem, order_id=o.id):
            move(db, user, i.product_id, "RESERVED", -i.quantity, "CANCEL", order=o.id)
    o.cancelled_at = stamp()
    status(db, user, o, "CANCELLED")
    return {"id": o.id}


def return_order(db, user, p):
    o = get(db, Order, p["id"])
    destination = p["destination"]
    if destination not in ["OWN_WAREHOUSE", "MARKETPLACE_WAREHOUSE", "DEFECTIVE"]:
        fail("Укажите место фактического возврата")
    if rows(db, Return, order_id=o.id):
        return {"id": o.id}
    if o.internal_status not in ["BOUGHT", "DELIVERY", "CANCELLED"] or not o.shipped_at:
        fail("Возврат возможен только после отправки")
    marketplace = get(db, Account, o.account_id).marketplace
    if marketplace == "avito" and destination == "MARKETPLACE_WAREHOUSE":
        fail("У Авито нет склада маркетплейса")
    previous = o.internal_status
    for i, a, b in allocations(db, o):
        if previous != "BOUGHT":
            move(
                db,
                user,
                i.product_id,
                "CUSTOMER_DELIVERY",
                -a.quantity,
                "RETURN",
                b.id,
                o.id,
            )
        move(db, user, i.product_id, destination, a.quantity, "RETURN", b.id, o.id)
        if destination == "DEFECTIVE":
            # Separate cost-loss event; quantity in DEFECTIVE is physical, not saleable.
            move(
                db,
                user,
                i.product_id,
                "LOSS_LEDGER",
                a.quantity,
                "RETURN_DEFECT",
                b.id,
                o.id,
            )
    o.returned_at = stamp()
    db.add(Return(order_id=o.id, destination=destination, comment=p.get("comment", "")))
    status(db, user, o, "RETURNED")
    audit(db, user, "orders", o.id, "Физический возврат", after=p)
    return {"id": o.id}
