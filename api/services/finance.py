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
