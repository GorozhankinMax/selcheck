from sqlalchemy import select, func
from api.db.models import *
from .common import *

LOCATIONS = [
    "OWN_WAREHOUSE",
    "RESERVED",
    "CUSTOMER_DELIVERY",
    "MARKETPLACE_WAREHOUSE",
    "CHINA_IN_TRANSIT",
    "DEFECTIVE",
]


def balance(db, product_id, location, batch_id=None):
    q = select(func.coalesce(func.sum(Movement.quantity), 0)).where(
        Movement.product_id == product_id, Movement.location == location
    )
    if batch_id is not None:
        q = q.where(Movement.batch_id == batch_id)
    return db.scalar(q)


def stock(db, pid):
    x = {loc: balance(db, pid, loc) for loc in LOCATIONS}
    x["available"] = x["OWN_WAREHOUSE"] - x["RESERVED"]
    return x


def display_stock(db, pid):
    # Legacy units deliberately have no new-batch cost or Movement records.
    # Add them only to read models, never to the stock used for new-unit allocation.
    from . import old_stock
    x = stock(db,pid)
    pool = old_stock.get_pool(db,pid)
    own = pool.value["quantity"] if pool else 0
    marketplace = 0
    for cls in (OzonRecord,YandexRecord):
        active = {r.client for r in rows(db,cls,kind="control",ref="start")}
        for row in rows(db,cls,kind="stock",ref=str(pid)):
            if row.client in active:
                marketplace += row.data.get("fbo",0)
    return {**x,"legacy_own":own,"legacy_marketplace":marketplace,
        "own_total":x["OWN_WAREHOUSE"]+own,"own_available_total":x["available"]+own,
        "marketplace_total":x["MARKETPLACE_WAREHOUSE"]+marketplace,
        "available_total":x["available"]+own+x["MARKETPLACE_WAREHOUSE"]+marketplace}


def move(
    db, user, pid, loc, qty, reason, batch=None, order=None, shipment=None, comment=""
):
    if qty:
        db.add(
            Movement(
                product_id=pid,
                location=loc,
                quantity=qty,
                reason=reason,
                batch_id=batch,
                order_id=order,
                shipment_id=shipment,
                actor_id=user.id,
                comment=comment,
            )
        )


def fifo(db, pid, qty):
    allocations = []
    for b in db.scalars(
        select(Batch)
        .where(Batch.product_id == pid)
        .order_by(Batch.received_at, Batch.id)
    ):
        n = min(qty, balance(db, pid, "OWN_WAREHOUSE", b.id))
        if n > 0:
            allocations.append((b, n))
            qty -= n
        if not qty:
            break
    if qty:
        fail("Недостаточно товара в FIFO-партиях")
    return allocations


def writeoff(db, user, p):
    pid = integer(p["product_id"], 1)
    qty = integer(p["quantity"], 1)
    reason = p["reason"]
    if reason not in ["DEFECT", "LOSS", "PERSONAL", "OTHER"]:
        fail("Неизвестная причина списания")
    if stock(db, pid)["available"] < qty:
        fail("Недостаточно доступного товара")
    for b, n in fifo(db, pid, qty):
        move(
            db,
            user,
            pid,
            "OWN_WAREHOUSE",
            -n,
            reason,
            b.id,
            comment=p.get("comment", ""),
        )
        if reason == "DEFECT":
            move(db, user, pid, "DEFECTIVE", n, reason, b.id)
    audit(db, user, "products", pid, "Списание", after=p)
    return {"id": pid}


def inventory_count(db, user, p):
    seen = set()
    for item in p["items"]:
        pid = integer(item["product_id"], 1)
        if pid in seen:
            fail("Повтор товара")
        seen.add(pid)
        get(db, Product, pid)
        current = stock(db, pid)
        actual = integer(item["actual"])
        expected = integer(item["expected"])
        if current["OWN_WAREHOUSE"] != expected:
            fail("Остаток изменился. Обновите инвентаризацию")
        if actual < current["RESERVED"]:
            fail("Фактический остаток меньше резерва. Сначала разберите заказы")
        diff = actual - expected
        if diff < 0:
            for b, n in fifo(db, pid, -diff):
                move(
                    db,
                    user,
                    pid,
                    "OWN_WAREHOUSE",
                    -n,
                    "INVENTORY_LOSS",
                    b.id,
                    comment=p.get("comment", ""),
                )
        if diff > 0:
            if item.get("unit_cost") is None:
                fail("Для найденного товара укажите себестоимость")
            b = Batch(
                product_id=pid,
                quantity=diff,
                total_cost_minor=money(item["unit_cost"]) * diff,
                preliminary=False,
                received_at=stamp(),
            )
            db.add(b)
            db.flush()
            move(
                db,
                user,
                pid,
                "OWN_WAREHOUSE",
                diff,
                "INVENTORY_GAIN",
                b.id,
                comment=p.get("comment", ""),
            )
        audit(
            db,
            user,
            "products",
            pid,
            "Инвентаризация",
            {"physical": expected},
            {"physical": actual, "difference": diff, "comment": p.get("comment", "")},
        )
    return {"ok": True}
