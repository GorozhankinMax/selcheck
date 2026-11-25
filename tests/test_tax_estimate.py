from datetime import timedelta
from tests.test_accounting import db, purchase, order, bought, actor
from api.db.models import Order, OzonRecord, YandexRecord
from api.services import economics, ozon_accounting as ledger
from api.services.common import get, stamp
from api.services.tax_estimate import bases


def test_real_city_components_and_missing_report(db, monkeypatch):
    from api.adapters import ozon_feed as feed
    purchase(db)
    oid = order(db, price="5744", mp="ozon")
    bought(db, oid, actual="5744")
    get(db, Order, oid).sync_source = "ozon"
    ledger.save(db, "shop", "posting", "city", {"lines":{"5501247713":{"ids":[oid],"old":0,"qty":1}}})
    ledger.save(db, "shop", "control", "net", {str(oid):267805})
    db.flush()
    missing = economics.calculate(db)[0][0]
    assert missing["tax"] == 0 and missing["tax_missing"]
    amount = lambda value: {"amount":value, "currency":"RUB"}
    raw = {"unit_number":"city", "accrued_category":"POSTING", "accrual_id":123,
        "total_amount":amount("2710.64"), "posting":{"delivery_schema":"Fbs", "products":[{
            "sku":5501247713, "quantity":1,
            "commission":{"sale_price":amount("1715.33"),"coinvestment":amount("17.15"),
                          "bonus":amount("4011.52"),"seller_price":amount("5744")}}]}}
    monkeypatch.setattr(feed, "pages", lambda *a,**k: iter([raw]))
    charges = feed.daily("2026-11-21")
    assert charges[0]["minor"] == 271064
    assert charges[0]["tax_components"] == [{"sku":"5501247713","cash_minor":173248}]
    ledger.save(db, "shop", "day", "2026-11-21", {"charges":charges})
    db.flush()
    entry = economics.calculate(db)[0][0]
    assert entry["tax"] == 10395 and not entry["tax_missing"]
    assert entry["profit"] == missing["profit"]
    report = economics.report(db, stamp()-timedelta(days=1), stamp()+timedelta(days=1))
    assert report["total"]["tax_missing_orders"] == 0
    get(db, Order, oid).internal_status = "RETURNED"
    db.flush()
    assert economics.calculate(db)[0][0]["tax"] == 0


def test_yandex_mixed_old_new_excludes_points_and_services(db):
    purchase(db)
    ids = [order(db, mp="yandex") for _ in range(2)]
    for oid in ids:
        bought(db, oid)
        get(db, Order, oid).sync_source = "yandex"
    ledger.save(db, "yandex/10", "posting", "mixed", {"lines":{"bag":{"ids":ids,"old":1,"qty":3}}})
    ledger.save(db, "yandex/10", "posting", "old", {"lines":{"bag":{"ids":[],"old":1,"qty":1}}})
    for ref, number, source, amount in [
        ("buyer","mixed","Платёж покупателя","1694"),
        ("points","mixed","Баллы за скидку Маркета","1296"),
        ("service","mixed","Оплата услуг Маркета","-500"),
        ("historical","old","Платёж покупателя","500"),
    ]:
        ledger.save(db,"yandex/10","transaction",ref,{
            "transactionId":ref,"orderId":number,"shopSku":"bag","count":3,
            "transactionSource":source,"transactionType":"Начисление",
            "transactionSum":amount,"transactionDate":"2026-11-21"})
    db.flush()
    assert bases(db) == {ids[0]:56467, ids[1]:56467}
    entries = economics.calculate(db)[0]
    assert sum(e["tax"] for e in entries) == 6776
    assert not any(e["tax_missing"] for e in entries)
    # A partial return must not reduce the taxable payment of another new unit.
    get(db, Order, ids[0]).internal_status = "RETURNED"
    ledger.save(db,"yandex/10","transaction","refund",{
        "transactionId":"refund","orderId":"mixed","shopSku":"bag","count":1,
        "transactionSource":"Возврат платежа покупателя","transactionType":"Возврат",
        "transactionSum":"-564.67","transactionDate":"2026-11-22"})
    db.flush()
    assert bases(db)[ids[1]] == 56467 and bases(db)[ids[0]] == 0


def test_tax_metadata_does_not_invalidate_fee_choice(db):
    purchase(db)
    oid = order(db, mp="ozon")
    fee = {"number":"unknown","currency":"RUB","skus":[],"minor":500,"kind":"POSTING"}
    _,_,pending = ledger.distribute(db,"shop",[fee],"2026-11-21")
    ledger.save(db,"shop","fee_choice",pending[0]["ref"],{"outside":False,"allocated":{str(oid):500}})
    db.flush()
    tracked,_,pending = ledger.distribute(db,"shop",[{**fee,"tax_components":[{"sku":"1","cash_minor":1000}]}],"2026-11-21")
    assert tracked == {oid:500} and not pending
