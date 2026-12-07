from decimal import Decimal
from api.db.models import *
from .common import *
from .inventory import move
from .purchase import payment


def create(db, user, p):
    if not p.get("items"):
        fail("Добавьте позиции")
    supplier_name = p.get("supplier", "").strip()
    if not supplier_name:
        fail("Укажите поставщика")
    suppliers = rows(db, Supplier, name=supplier_name)
    supplier = suppliers[0] if suppliers else Supplier(name=supplier_name)
    db.add(supplier)
    db.flush()
    s = Shipment(
        number=p["number"].strip(),
        supplier_id=supplier.id,
        ordered_at=stamp(p.get("date")),
        comment=p.get("comment", ""),
    )
    if not s.number:
        fail("Укажите номер поставки")
    db.add(s)
    db.flush()
    terms = payment(p) if p.get("currency") == "CNY" else None
    s.purchase_terms = terms
    total = 0
    for index, i in enumerate(p["items"]):
        product = get(db, Product, integer(i["product_id"], 1))
        q = integer(i["quantity"], 1)
        cost = terms["allocations"][index] if terms else money(i["unit_cost"]) * q
        total += cost
        dims = {
            k: integer(getattr(product, k))
            for k in ["weight_g", "length_mm", "width_mm", "height_mm"]
        }
        db.add(
            ShipmentItem(
                shipment_id=s.id,
                product_id=product.id,
                quantity=q,
                purchase_minor=cost,
                unit_cny_minor=money(i["unit_cost"]) if terms else None,
                **dims
            )
        )
        move(db, user, product.id, "CHINA_IN_TRANSIT", q, "PURCHASE", shipment=s.id)
    db.add(
        Cash(
            amount_minor=-total,
            date=s.ordered_at,
            label="Закупка " + s.number,
            shipment_id=s.id,
        )
    )
    audit(db, user, "shipments", s.id, "Создана поставка", after=p)
    return {"id": s.id}


def receive(db, user, p):
    s = get(db, Shipment, p["id"])
    if s.status == "RECEIVED":
        return {"id": s.id}
    items = rows(db, ShipmentItem, shipment_id=s.id)
    received = {integer(i["id"], 1): integer(i["received"]) for i in p["items"]}
    if len(received) != len(p["items"]) or set(received) != set(i.id for i in items):
        fail("Укажите фактическое количество для каждой позиции")
    s.received_at = stamp(p.get("date"))
    if s.received_at < stamp(s.ordered_at):
        fail("Приемка не может быть раньше заказа поставки")
    for i in items:
        n = received[i.id]
        if n > i.quantity:
            fail("Излишек оформите инвентаризацией с известной себестоимостью")
        i.received = n
        # Shortages are an explicit inventory loss; costs divide across ordered units.
        b = Batch(
            product_id=i.product_id,
            shipment_item_id=i.id,
            quantity=i.quantity,
            total_cost_minor=i.purchase_minor + i.delivery_minor + i.direct_minor,
            preliminary=s.delivery_minor is None,
            received_at=s.received_at,
        )
        db.add(b)
        db.flush()
        move(
            db,
            user,
            i.product_id,
            "CHINA_IN_TRANSIT",
            -i.quantity,
            "RECEIPT",
            shipment=s.id,
        )
        move(
            db,
            user,
            i.product_id,
            "OWN_WAREHOUSE",
            i.quantity,
            "RECEIPT",
            b.id,
            shipment=s.id,
        )
        move(
            db,
            user,
            i.product_id,
            "OWN_WAREHOUSE",
            n - i.quantity,
            "SHORTAGE",
            b.id,
            shipment=s.id,
        )
    s.status = "RECEIVED"
    audit(db, user, "shipments", s.id, "Принята поставка", after=p)
    return {"id": s.id}


def costs(db, user, p):
    s = get(db, Shipment, p["id"])
    before = serialize(s)
    items = rows(db, ShipmentItem, shipment_id=s.id)
    for i in items:
        product = get(db, Product, i.product_id)
        for key in ["weight_g", "length_mm", "width_mm", "height_mm"]:
            setattr(i, key, getattr(product, key))
    delivery = money(p["delivery"])
    direct = money(p.get("direct", "0"))
    if "total_usd" in p:
        from .delivery import calculate
        s.delivery_terms = calculate(items, p)
        allocated = [x["freight_minor"] + x["insurance_minor"] + x["packaging_minor"] for x in s.delivery_terms["items"]]
    elif p.get("shares"):
        shares = {integer(x["id"], 1): money(x["amount"]) for x in p["shares"]}
        if set(shares) != set(x.id for x in items) or sum(shares.values()) != delivery:
            fail("Распределение должно точно совпадать с доставкой")
        allocated = [shares[i.id] for i in items]
    else:
        from .delivery import weight
        allocated = split(delivery, [weight(i) for i in items]) if delivery else [0]*len(items)
    from .delivery import extras
    entries = p.get("extra_costs", s.extra_costs)
    if entries is None:
        entries = [{"name": "Ранее внесенные прямые расходы", "amount": str(Decimal(direct)/100), "rule": "purchase"}] if direct else []
    s.extra_costs, extra = extras(items, entries)
    direct = sum(extra)
    diff = delivery + direct - (s.delivery_minor or 0) - s.direct_minor
    if diff:
        db.add(
            Cash(
                amount_minor=-diff,
                date=stamp(p.get("date")),
                label="Доставка / прямые расходы " + s.number,
                shipment_id=s.id,
            )
        )
    s.delivery_minor = delivery
    s.direct_minor = direct
    for i, d, e in zip(items, allocated, extra):
        i.delivery_minor = d
        i.direct_minor = e
        for b in rows(db, Batch, shipment_item_id=i.id):
            b.total_cost_minor = i.purchase_minor + d + e
            b.preliminary = False
    audit(db, user, "shipments", s.id, "Уточнена себестоимость", before, serialize(s))
    return {"id": s.id}


def edit_snapshot(db, shipment):
    return {"shipment": serialize(shipment), "items": [serialize(i) for i in sorted(rows(db, ShipmentItem, shipment_id=shipment.id), key=lambda i: i.id)]}


def edit_token(db, shipment):
    import hashlib, json
    return hashlib.sha256(json.dumps(edit_snapshot(db, shipment), sort_keys=True).encode()).hexdigest()


def update(db, user, p):
    s = get(db, Shipment, p["id"])
    if p.get("edit_token") != edit_token(db, s):
        fail("Поставка изменилась. Обновите экран и откройте редактирование заново")
    before = edit_snapshot(db, s)
    number = p["number"].strip()
    supplier_name = p["supplier"].strip()
    if not number or not supplier_name:
        fail("Укажите номер поставки и поставщика")
    date = stamp(p["date"])
    if s.received_at and date > stamp(s.received_at):
        fail("Оплата товара не может быть позже приемки")
    items = rows(db, ShipmentItem, shipment_id=s.id)
    old_total = sum(i.purchase_minor for i in items)
    old_date = stamp(s.ordered_at)
    if "items" in p:
        if not p["items"]:
            fail("В поставке должен остаться хотя бы один товар")
        additions = [i for i in p["items"] if not i.get("id")]
        existing = [i for i in p["items"] if i.get("id")]
        incoming = {integer(i["id"], 1): i for i in existing}
        if len(incoming) != len(existing) or not set(incoming).issubset({i.id for i in items}):
            fail("Состав позиций изменился. Обновите экран")
        removed = [i for i in items if i.id not in incoming]
        if removed:
            if s.status != "TRANSIT" or s.delivery_minor is not None or s.direct_minor or any(
                i.received is not None or rows(db, Batch, shipment_item_id=i.id) for i in removed
            ):
                fail("Удалять товары можно только до приемки и распределения доставки")
            for i in removed:
                move(db, user, i.product_id, "CHINA_IN_TRANSIT", -i.quantity, "PURCHASE_CORRECTION", shipment=s.id)
                db.delete(i)
            items = [i for i in items if i.id in incoming]
        added_ids = set()
        if additions:
            if s.status != "TRANSIT" or s.delivery_minor is not None or s.direct_minor:
                fail("Добавлять товары можно только до приемки и распределения доставки")
            product_ids = {i.product_id for i in items}
            for value in additions:
                product = get(db, Product, integer(value["product_id"], 1))
                if product.id in product_ids:
                    fail("Товар уже есть в поставке — измените его количество")
                product_ids.add(product.id)
                i = ShipmentItem(shipment_id=s.id, product_id=product.id, quantity=1, purchase_minor=0,
                    **{k: getattr(product, k) for k in ["weight_g", "length_mm", "width_mm", "height_mm"]})
                db.add(i)
                db.flush()
                added_ids.add(i.id)
                items.append(i)
                incoming[i.id] = value
        cny = p.get("currency") == "CNY"
        if s.purchase_terms and not cny:
            fail("Для этой поставки укажите расчет в юанях")
        terms = payment({**p, "items": [incoming[i.id] for i in items]}) if cny else None
        if terms != s.purchase_terms and (s.status != "TRANSIT" or s.delivery_minor is not None or s.direct_minor):
            fail("Расчет закупки можно менять только до приемки и распределения доставки")
        for index, i in enumerate(items):
            value = incoming[i.id]
            qty = integer(value["quantity"], 1)
            purchase = terms["allocations"][index] if terms else money(value["unit_cost"]) * qty
            if i.id in added_ids or qty != i.quantity or purchase != i.purchase_minor or (terms and money(value["unit_cost"]) != i.unit_cny_minor):
                if s.status != "TRANSIT" or s.delivery_minor is not None or s.direct_minor:
                    fail("Количество и закупочную цену можно менять только до приемки и распределения доставки")
                move(db, user, i.product_id, "CHINA_IN_TRANSIT", qty - (0 if i.id in added_ids else i.quantity), "PURCHASE_CORRECTION", shipment=s.id)
                i.quantity = qty
                i.purchase_minor = purchase
            i.unit_cny_minor = money(value["unit_cost"]) if terms else None
        s.purchase_terms = terms
    suppliers = rows(db, Supplier, name=supplier_name)
    supplier = suppliers[0] if suppliers else Supplier(name=supplier_name)
    db.add(supplier)
    db.flush()
    s.number = number
    s.supplier_id = supplier.id
    s.ordered_at = date
    s.comment = p.get("comment", "")
    total = sum(i.purchase_minor for i in items)
    if total != old_total or date != old_date:
        # Correct the recorded purchase, preserving every original cash event.
        db.add(Cash(amount_minor=old_total, date=old_date, label="Сторно закупки при исправлении " + number, shipment_id=s.id))
        db.add(Cash(amount_minor=-total, date=date, label="Исправленная закупка " + number, shipment_id=s.id))
    db.flush()
    audit(db, user, "shipments", s.id, "Исправлена поставка", before, edit_snapshot(db, s))
    return {"id": s.id}


def rename_document(db, user, p):
    doc = get(db, ShipmentDocument, p["id"])
    title = str(p.get("title", "")).strip()
    if not title or len(title) > 200:
        fail("Название документа должно содержать от 1 до 200 символов")
    before = {"title": doc.title, "document_id": doc.id}
    doc.title = title
    audit(db, user, "shipments", doc.shipment_id, "Переименован документ", before, {"title": title, "document_id": doc.id})
    return serialize(doc)
