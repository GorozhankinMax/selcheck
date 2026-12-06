from decimal import Decimal
from api.db.models import *
from .common import *

CATEGORIES = ["Продвижение Авито", "Каршеринг", "Упаковка", "Налог", "Прочее"]


def expense(db, user, p):
    amount = money(p["amount"])
    if not amount:
        fail("Укажите сумму больше нуля")
    if p["category"] not in CATEGORIES:
        fail("Некорректная категория")
    e = Expense(
        amount_minor=amount,
        category=p["category"],
        date=stamp(p.get("date")),
        comment=p.get("comment", ""),
        marketplace=p.get("marketplace") or None,
        shipment_id=p.get("shipment_id") or None,
        rule=p.get("rule", "revenue"),
    )
    if e.rule not in ["revenue", "quantity"]:
        fail("Некорректный способ распределения")
    if e.category == "Продвижение Авито":
        e.marketplace = "avito"
        e.period_start = stamp(p["period_start"])
        e.period_end = stamp(p["period_end"])
        if e.period_start >= e.period_end:
            fail("Некорректный период продвижения")
    if e.shipment_id:
        get(db, Shipment, e.shipment_id)
    if e.marketplace:
        get(db, Marketplace, e.marketplace)
    db.add(e)
    db.flush()
    for pid in set(p.get("product_ids", [])):
        get(db, Product, pid)
        db.add(ExpenseProduct(expense_id=e.id, product_id=pid))
    db.add(Cash(amount_minor=-amount, date=e.date, label=e.category, expense_id=e.id))
    audit(db, user, "expenses", e.id, "Добавлен расход", after=p)
    return {"id": e.id}


def void_expense(db, user, p):
    e = get(db, Expense, p["id"])
    if e.voided:
        return {"id": e.id}
    e.voided = True
    db.add(
        Cash(
            amount_minor=e.amount_minor,
            date=stamp(),
            label="Сторно: " + e.category,
            expense_id=e.id,
        )
    )
    audit(
        db,
        user,
        "expenses",
        e.id,
        "Сторно расхода",
        after={"comment": p.get("comment", "")},
    )
    return {"id": e.id}


AUTO_RECEIPT = "Выкуп Авито · заказ #"


def marketplace_receipt(db, user, p):
    marketplace = p.get("marketplace")
    if marketplace not in ("ozon", "yandex"):
        fail("Выберите Ozon или Яндекс Маркет")
    amount = money(p["amount"])
    if not amount:
        fail("Укажите сумму больше нуля")
    if not p.get("date"):
        fail("Укажите дату поступления")
    date = stamp(p["date"])
    if date > stamp():
        fail("Дата поступления не может быть в будущем")
    reference = str(p.get("reference") or "").strip().removeprefix("№").strip().casefold() or None
    comment = str(p.get("comment") or "").strip()
    if reference and len(reference) > 120 or len(comment) > 500:
        fail("Номер документа — до 120 символов, комментарий — до 500")
    account = min(rows(db, Account, marketplace=marketplace), key=lambda a:a.id)
    if reference and rows(db, Payout, account_id=account.id, reference=reference):
        fail("Поступление с таким номером документа уже внесено")
    receipt = Payout(account_id=account.id, amount_minor=amount, date=date, reference=reference)
    db.add(receipt)
    db.flush()
    label = "Поступление · " + ("Ozon" if marketplace == "ozon" else "Яндекс Маркет")
    if reference:
        label += " · документ №" + reference
    if comment:
        label += " · " + comment
    db.add(Cash(amount_minor=amount, date=date, label=label, payout_id=receipt.id))
    audit(db, user, "payouts", receipt.id, "Фактическое поступление с маркетплейса",
          after={"marketplace":marketplace,"amount_minor":amount,"date":date.isoformat(),
                 "reference":reference,"comment":comment})
    return {"id":receipt.id}


def automatic_receipt(db, order):
    links = rows(db, PayoutOrder, order_id=order.id)
    return bool(links and any(c.label.startswith(AUTO_RECEIPT)
        for c in rows(db, Cash, payout_id=links[0].payout_id)))


def receive_avito_buyout(db, user, order):
    """Buyout is receipt under the owner's policy; preserve manual payments."""
    if get(db, Account, order.account_id).marketplace != "avito":
        return
    links = rows(db, PayoutOrder, order_id=order.id)
    amount, date = order.actual_minor, order.bought_at
    if links:
        if not automatic_receipt(db, order):
            return
        receipt = get(db, Payout, links[0].payout_id)
        previous = sum(c.amount_minor for c in rows(db, Cash, payout_id=receipt.id))
        if previous == amount and stamp(receipt.date) == stamp(date):
            return
        # Cash is append-only. Correct the previous receipt without rewriting it.
        db.add(Cash(amount_minor=-previous, date=receipt.date,
                    label=AUTO_RECEIPT + str(order.id) + " · сторно", payout_id=receipt.id))
        receipt.amount_minor, receipt.date = amount, date
    else:
        receipt = Payout(account_id=order.account_id, amount_minor=amount, date=date)
        db.add(receipt)
        db.flush()
        db.add(PayoutOrder(payout_id=receipt.id, order_id=order.id))
    db.add(Cash(amount_minor=amount, date=date, label=AUTO_RECEIPT + str(order.id), payout_id=receipt.id))
    audit(db, user, "payouts", receipt.id, "Поступление при выкупе Авито",
          after={"order_id":order.id,"amount_minor":amount,"date":stamp(date).isoformat()})


def backfill_avito_receipts(db):
    for order in rows(db, Order, internal_status="BOUGHT"):
        if get(db, Account, order.account_id).marketplace != "avito" or rows(db, PayoutOrder, order_id=order.id):
            continue
        history = rows(db, OrderHistory, order_id=order.id, status="BOUGHT")
        user = get(db, User, max(history, key=lambda x:x.id).actor_id) if history else next(iter(rows(db, User, role="admin")), None)
        if user is None:
            fail("Не найден автор выкупа для переноса поступлений Авито")
        receive_avito_buyout(db, user, order)


def payout(db, user, p):
    ids = sorted(set(p["ids"]))
    if not ids:
        fail("Выберите выкупы")
    orders = [get(db, Order, id) for id in ids]
    if any(get(db, Account, o.account_id).marketplace != "avito" for o in orders):
        fail("Эта форма отмечает только поступления по заказам Авито")
    if len(set(o.account_id for o in orders)) != 1:
        fail("Одна выплата должна относиться к одному аккаунту")
    if any(
        o.internal_status != "BOUGHT" or rows(db, PayoutOrder, order_id=o.id)
        for o in orders
    ):
        fail("Выкуп уже оплачен или недоступен")
    amount = money(p["amount"])
    expected = sum(o.actual_minor for o in orders)
    if amount != expected:
        fail(
            f"Сумма выбранных выкупов: {Decimal(expected)/100} ₽. Уточните выкупы перед выплатой"
        )
    v = Payout(
        account_id=orders[0].account_id, amount_minor=amount, date=stamp(p.get("date"))
    )
    db.add(v)
    db.flush()
    for o in orders:
        db.add(PayoutOrder(payout_id=v.id, order_id=o.id))
    db.add(
        Cash(
            amount_minor=amount,
            date=v.date,
            label="Выплата · " + get(db, Account, v.account_id).name,
            payout_id=v.id,
        )
    )
    audit(db, user, "payouts", v.id, "Получена выплата", after=p)
    return {"id": v.id}


def transaction(db, user, p, source="manual"):
    o = get(db, Order, p["id"])
    kind = p["kind"]
    if kind not in ["commission", "logistics", "promotion", "other", "fee_refund"]:
        fail("Неизвестное удержание")
    external_id = f"{o.account_id}:{p['external_id']}" if p.get("external_id") else None
    if external_id:
        old = rows(db, FinancialTransaction, external_id=external_id)
        if old:
            return {"id": old[0].id, "duplicate": True}
    amount = money(p["amount"])
    f = FinancialTransaction(
        order_id=o.id,
        kind=kind,
        amount_minor=-amount if kind == "fee_refund" else amount,
        external_id=external_id,
        source=source,
    )
    db.add(f)
    db.flush()
    audit(db, user, "financial_transactions", f.id, "Начисление", after=p)
    return {"id": f.id}


def refund_cash(db, user, p):
    o = get(db, Order, p["id"])
    if o.internal_status != "RETURNED":
        fail("Заказ не возвращен")
    if not rows(db, PayoutOrder, order_id=o.id):
        fail("По заказу еще не получена выплата")
    amount = money(p["amount"])
    already = -sum(x.amount_minor for x in rows(db, Cash, order_id=o.id))
    if amount <= 0 or amount + already > (o.actual_minor or 0):
        fail("Сумма возврата превышает полученный выкуп")
    db.add(
        Cash(
            amount_minor=-amount,
            date=stamp(p.get("date")),
            label="Возврат денег по заказу #" + str(o.id),
            order_id=o.id,
        )
    )
    audit(db, user, "orders", o.id, "Возврат денег", after=p)
    return {"id": o.id}
