"""Approximate tax on tracked (new-stock) marketplace sales, not a tax return."""
from collections import defaultdict
from api.db.models import OzonRecord, YandexRecord, Order
from .common import rows, split


def allocate(post, sku, amount, db=None, refund=False):
    lines = post.data.get("lines", {}) if post else {}
    if sku:
        line = lines.get(str(sku))
    else:
        line = next(iter(lines.values()), None) if len(lines) == 1 else None
    if not line:
        return {}
    ids = line.get("ids", [])
    old = line.get("old", 0)
    if refund and db is not None:
        ids = [oid for oid in ids if (order := db.get(Order, oid)) and order.internal_status == "RETURNED"]
        old = line.get("returned_old", 0)
    if not ids:
        return {}
    portions = split(abs(amount), [1] * len(ids) + ([old] if old else []))
    return {oid: value * (-1 if amount < 0 else 1) for oid, value in zip(ids, portions)}


def bases(db):
    from . import ozon_accounting as ledger
    from api.adapters import yandex_reports
    result = defaultdict(int)
    for day in rows(db, OzonRecord, kind="day"):
        for fee in day.data.get("charges", []):
            post = ledger.record(db, day.client, "posting", fee.get("number") or "")
            for part in fee.get("tax_components", []):
                for oid, amount in allocate(post, part["sku"], part["cash_minor"]).items():
                    result[oid] += amount
    # Ozon itself purchases these units. Use the purchase amount before
    # logistics, only for units not settled through ordinary accruals.
    for snapshot in rows(db, OzonRecord, kind="control", ref="buyout_net"):
        for oid, amount in snapshot.data.items():
            result.setdefault(int(oid), amount)
    # The transaction report preserves buyer payments separately from points,
    # services and bank payouts. Do not infer taxable cash from the signed net.
    sources = {"платеж покупателя", "возврат платежа покупателя",
               "платеж за скидку маркетплейса", "возврат за скидку маркетплейса",
               "платеж за скидку по баллам яндекс плюс", "возврат за скидку по баллам яндекс плюс"}
    for row in rows(db, YandexRecord, kind="transaction"):
        raw = row.data
        source = str(raw.get("transactionSource") or "").strip().lower().replace("ё", "е")
        if source not in sources:
            continue
        try:
            fee = yandex_reports.charge(raw)
        except (ValueError, KeyError, TypeError):
            continue
        post = ledger.record(db, row.client, "posting", fee["number"])
        sku = fee["skus"][0] if len(fee["skus"]) == 1 else None
        for oid, amount in allocate(post, sku, fee["minor"], db, source.startswith("возврат")).items():
            result[oid] += amount
    return dict(result)
