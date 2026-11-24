"""Shared legacy own-warehouse pool. All callers hold the accounting writer lock."""
from api.db.models import Setting, OzonRecord, YandexRecord
from .common import rows, fail, stamp, integer, audit

PREFIX = "legacy_own_stock_"


def set_quantity(db, user, payload):
    pid = integer(payload["product_id"], 1)
    quantity = integer(payload["quantity"])
    pool = get_pool(db, pid)
    if not pool:
        fail("Учет старого остатка товара еще не запущен")
    before = dict(pool.value)
    if before["quantity"] != integer(payload["expected"]):
        fail("Остаток изменился после загрузки. Обновите данные и повторите сверку")
    adjust(db, pid, quantity - before["quantity"])
    audit(db, user, "products", pid, "Сверка общего старого остатка", before=before, after=dict(pool.value))
    return {"ok":True,"quantity":quantity}


def get_pool(db, pid):
    return db.get(Setting, PREFIX + str(pid))


def snapshot(db):
    return {r.key[len(PREFIX):]:r.value for r in db.query(Setting).filter(Setting.key.startswith(PREFIX))}


def initialize(db, pid, quantity, as_of):
    pool = get_pool(db, pid)
    if pool:
        return pool.value
    # Existing independent ledgers cannot be merged by guessing their overlap.
    for cls in (OzonRecord, YandexRecord):
        for control in rows(db, cls, kind="control", ref="start"):
            if str(pid) in control.data.get("opening", {}):
                fail("Для товара уже запущен раздельный учет. Перед объединением нужна сверка старого остатка.")
    value = {"quantity": quantity, "initial": quantity, "as_of": stamp(as_of).isoformat()}
    db.add(Setting(key=PREFIX+str(pid), value=value))
    db.flush()
    return value


def available(db, client_row, pid, scheme):
    pool = get_pool(db, pid) if scheme == "fbs" else None
    return pool.value["quantity"] if pool else client_row.data[scheme]


def adjust(db, pid, change):
    pool = get_pool(db, pid)
    if not pool:
        return False
    qty = pool.value["quantity"] + change
    if qty < 0:
        fail("Недостаточно общего старого остатка")
    pool.value = {**pool.value, "quantity": qty}
    # Keep the per-market read models synchronized, never add them together.
    for cls in (OzonRecord, YandexRecord):
        for row in rows(db, cls, kind="stock", ref=str(pid)):
            row.data = {**row.data, "fbs": qty}
    return True
