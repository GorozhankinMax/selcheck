from datetime import timedelta
from api.db.models import OzonLink, User, Order
from api.services import ozon_accounting as ledger, ozon_sync, economics, inventory
from api.services.common import rows, stamp
from test_api import setup, cmd


def test_cutover_late_fee_mixed_sale_and_old_fbo_return(setup, monkeypatch):
    client, admin, member, sessions = setup
    monkeypatch.setenv("OZON_CLIENT_ID", "store")
    monkeypatch.setenv("OZON_API_KEY", "test")
    monkeypatch.setattr(ozon_sync.feed, "buyouts", lambda *args: [])
    monkeypatch.setattr(ozon_sync, "Session", sessions)
    monkeypatch.setattr("api.adapters.ozon_stock.available_fbo", lambda offers: {o:0 for o in offers})
    start = stamp()
    with sessions.begin() as db:
        db.add(OzonLink(product_id=1, client_id="store", external_id=555, offer_id="bag"))
    draft = {"product_id":1, "as_of":start.isoformat(), "fbs":1, "fbo":0}
    assert cmd(client, admin, "ozon.opening.save", draft).status_code == 200
    assert cmd(client, member, "ozon.start", {}).status_code == 403
    assert cmd(client, admin, "ozon.start", {}).status_code == 200
    assert cmd(client, admin, "ozon.opening.save", draft).status_code == 422
    with sessions() as db:
        start = stamp(ledger.record(db,"store","control","start").data["opening"]["1"]["as_of"])
    def posting(number, date, scheme, qty):
        return {"number":number, "date":date.isoformat(), "scheme":scheme,"status":"delivered",
                "delivered_at":date.isoformat(),"items":[{"offer_id":"bag","sku":99,
                "quantity":qty,"price":"3000.0000","currency_code":"RUB"}]}
    old = posting("old", start-timedelta(days=2),"fbs",1)
    mixed = posting("mixed", start,"fbs",2)
    resale = posting("resale", start+timedelta(seconds=2),"fbo",1)
    ret = {"id":"r","number":"old","offer":"bag","scheme":"fbs","date":start.isoformat(),
           "qty":1,"sku":"99","destination":"fbo"}
    events = [(stamp(e["date"]), kind, ref, e) for kind, ref, e in
              [(0,"old",old),(0,"mixed",mixed),(1,"r",ret),(0,"resale",resale)]]
    def charge(number, amount):
        return {"number":number,"kind":"POSTING","skus":["99"],"minor":amount,"currency":"RUB",
                "quantity":2 if number=="mixed" else 1}
    charges = [charge("old",-1500), charge("mixed",520000), charge("resale",260000)]
    monkeypatch.setattr(ozon_sync, "gather",lambda *args:(events,charges))
    ozon_sync.sync()
    charges[1] = charge("mixed",500000)
    ozon_sync.sync()
    with sessions() as db:
        order, = rows(db, Order)
        assert order.internal_status == "BOUGHT"
        assert inventory.stock(db,1)["available"] == 99
        assert ledger.record(db,"store","stock",1).data == {"fbs":0,"fbo":0}
        progress = ledger.record(db,"store","control","progress").data
        assert progress["issues"] == [] and [f["minor"] for f in progress["pending"]] == [500000]
        assert progress["excluded"] == 258500
        assert ledger.resolve_fee(db, rows(db,User)[0], {"ref":progress["pending"][0]["ref"],"order_id":order.id})["ok"]
        new, excluded, pending = ledger.distribute(db,"store",charges,progress["pending"][0]["date"])
        assert new[order.id] == 500000 and excluded == 258500 and not pending
        entry, = economics.calculate(db)[0]
        assert entry["revenue"] - entry["fees"] == 0
        assert entry["cost"] == 10000
        assert entry["profit"] == -10000
        assert entry["tax"] == 0 and entry["tax_missing"]
        for quantity in (1, None):
            net, outside, pending = ledger.distribute(db, "store", [{**charges[1],"quantity":quantity}])
            assert not net and not outside and len(pending) == 1


def test_day_snapshot_keeps_identical_rows_and_shared_costs_for_review(monkeypatch):
    from api.adapters import ozon_feed as feed
    def page(path, body):
        fee = {"unit_number":"advert","accrued_category":"NON_ITEM",
               "total_amount":{"amount":"-1.0100","currency":"RUB"}}
        return {"accruals":[fee], "last_id":"2" if not body["last_id"] else ""}
    monkeypatch.setattr(feed,"diagnostic_request",page)
    result = feed.daily("2026-11-03")
    assert [f["minor"] for f in result] == [-101,-101]


def test_unresolved_ozon_return_keeps_fbs_orders_moving(setup, monkeypatch):
    client, admin, _, sessions = setup
    monkeypatch.setenv("OZON_CLIENT_ID", "store")
    monkeypatch.setenv("OZON_API_KEY", "test")
    monkeypatch.setattr(ozon_sync.feed, "buyouts", lambda *args: [])
    monkeypatch.setattr(ozon_sync, "Session", sessions)
    monkeypatch.setattr("api.adapters.ozon_stock.available_fbo", lambda offers: {o:0 for o in offers})
    with sessions.begin() as db:
        db.add(OzonLink(product_id=1, client_id="store", external_id=555, offer_id="bag"))
    assert cmd(client, admin, "ozon.opening.save", {
        "product_id":1, "as_of":stamp().isoformat(), "fbs":2, "fbo":0}).status_code == 200
    assert cmd(client, admin, "ozon.start", {}).status_code == 200
    now = stamp()
    ret = {"id":"unresolved", "number":"old", "offer":"bag", "sku":"99",
           "qty":1, "date":now.isoformat(), "scheme":"fbs", "destination":None, "final":True}
    def posting(number, scheme, seconds):
        return {"number":number,"date":(now+timedelta(seconds=seconds)).isoformat(),
                "status":"awaiting_packaging", "scheme":scheme,
                "items":[{"offer_id":"bag","sku":99,"quantity":1,"price":"3000","currency_code":"RUB"}]}
    own = posting("own", "fbs", 1)
    warehouse = posting("warehouse", "fbo", 2)
    events = [(stamp(ret["date"]),1,"unresolved",ret),
              (stamp(own["date"]),0,"own",own),
              (stamp(warehouse["date"]),0,"warehouse",warehouse)]
    monkeypatch.setattr(ozon_sync,"gather",lambda *args:(events,[]))
    ozon_sync.sync()
    ozon_sync.sync()
    with sessions() as db:
        assert ledger.record(db,"store","stock",1).data["fbs"] == 1
        assert ledger.record(db,"store","posting","own").data["lines"]["99"]["old"] == 1
        assert ledger.record(db,"store","posting","warehouse") is None
        issues = ledger.record(db,"store","control","progress").data["issues"]
        assert {i["ref"] for i in issues} == {"unresolved","warehouse"}


def test_detail_quantity_requires_unique_matching_financial_row(monkeypatch):
    day = "2026-10-15"
    charge = {"kind":"POSTING","number":"12-34-1","type":7,"currency":"RUB","minor":-9900,"skus":["99"]}
    detail = {"sku":99,"type_id":7,"accrual_date":day,"quantity":1,"accrued":{"currency":"RUB","amount":"-99.00"}}
    details = [detail]
    monkeypatch.setattr(ozon_sync.feed, "fetch", lambda *_: {"posting_accruals":[{"posting_number":"12-34-1","accruals":details}]})
    def enriched():
        f = dict(charge)
        ozon_sync.confirm_mixed_quantities([f], day, {("12-34-1","99")})
        return f.get("quantity")
    assert enriched() == 1
    detail["quantity"] = 2
    assert enriched() == 2
    details.append(dict(detail))
    assert enriched() is None
    details[0].update(quantity=1, accrued={"currency":"RUB","amount":"-45.00"})
    details[1].update(quantity=1, accrued={"currency":"RUB","amount":"-54.00"})
    charges = [dict(charge)]
    ozon_sync.confirm_mixed_quantities(charges, day, {("12-34-1","99")})
    assert [r["minor"] for r in charges] == [-4500, -5400]


def test_reserved_sale_and_cancellation_restore_old_and_new_once(setup):
    from api.adapters.ozon_feed import posting_item

    _, _, _, sessions = setup
    with sessions.begin() as db:
        now = stamp()
        config = {"offers":{"bag":1},"opening":{"1":{"as_of":now.isoformat()}}}
        ledger.save(db,"store","stock",1,{"fbs":1,"fbo":0})
        post = {"number":"cancel","date":now.isoformat(),"status":"awaiting_packaging",
                "scheme":"fbs","items":[posting_item({"sku":99,"offer_id":"bag","quantity":2,
                "price":{"amount":"5744","currency":"RUB"}})]}
        user = rows(db,User)[0]
        ledger.apply_post(db,user,"store",config,post)
        assert inventory.stock(db,1)["RESERVED"] == 1
        assert rows(db,Order)[0].original_minor == 574400
        assert ledger.record(db,"store","stock",1).data["fbs"] == 0
        post.update(status="cancelled",after_ship=False)
        ledger.apply_post(db,user,"store",config,post)
        ledger.apply_post(db,user,"store",config,post)
        assert inventory.stock(db,1)["available"] == 100
        assert ledger.record(db,"store","stock",1).data["fbs"] == 1
        assert rows(db,Order)[0].internal_status == "CANCELLED"

def test_service_charge_uses_exact_posting_and_preserves_ambiguity():
    from api.services.ozon_accounting import fee_target
    fee = {"currency": "RUB", "kind": "SERVICE", "skus": [], "minor": -5641}
    assert fee_target(fee, {"3536686590": {"qty": 1, "ids": [12]}}) == 12
    assert fee_target(fee, {"3536686590": {"qty": 1, "ids": []}}) == "outside"
    assert fee_target(fee, {}) is None
    assert fee_target(fee, {"3536686590": {"qty": 2, "ids": [12, 13]}}) is None
    fee["skus"] = ["other"]
    assert fee_target(fee, {"3536686590": {"qty": 1, "ids": [12]}}) is None
