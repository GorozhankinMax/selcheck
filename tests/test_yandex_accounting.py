import io
import json
import zipfile
from datetime import timedelta
import pytest
from api.db.models import YandexLink, YandexRecord, Order, User, OzonRecord
from api.services import yandex_accounting as ledger, yandex_sync as sync, economics, inventory
from api.services.ozon_accounting import apply_post, apply_return
from api.services.common import rows, stamp
from api.adapters import yandex_feed as feed, yandex_reports as reports
from test_api import setup, cmd


def prepare(setup, monkeypatch):
    client,admin,member,sessions = setup
    from api import yandex_routes
    monkeypatch.setattr(yandex_routes,"Session",sessions)
    monkeypatch.setattr(sync,"Session",sessions)
    monkeypatch.setattr(feed,"shop",lambda _: {"campaign":10,"business":20,"model":"FBS","name":"Market"})
    assert cmd(client,admin,"yandex.configure",{"campaign":10}).status_code==200
    with sessions.begin() as db:
        db.add(YandexLink(product_id=1,business_id=20,offer_id="bag"))
        ledger.save(db,"yandex/10","control","checked",{"at":stamp().isoformat(),"recognized":True})
    now=stamp()
    assert cmd(client,admin,"yandex.opening.save",{"campaign":10,"product_id":1,"as_of":now.isoformat(),"fbs":1,"fbo":0}).status_code==200
    assert cmd(client,member,"yandex.start",{"campaign":10,"confirmed":True}).status_code==403
    assert cmd(client,admin,"yandex.start",{"campaign":10}).status_code==422
    assert cmd(client,admin,"yandex.start",{"campaign":10,"confirmed":True}).status_code==200
    return client,admin,sessions,now


def post(number,when,qty=1,scheme="fbs"):
    return {"number":number,"date":when.isoformat(),"scheme":scheme,"status":"delivered",
            "items":[{"sku":"bag","offer_id":"bag","quantity":qty,"price":"1000","currency_code":"RUR"}]}


def transaction(ref,number,amount,kind="Начисление"):
    return {"transactionId":ref,"partnerId":10,"orderId":number,"shopSku":"bag","count":1,
            "transactionSum":amount,"transactionType":kind,"transactionSource":"Платеж",
            "transactionDate":"2026-11-06","paymentStatus":"Выплачен"}


def test_cutover_idempotency_late_fees_and_return(setup,monkeypatch):
    client,admin,sessions,now=prepare(setup,monkeypatch)
    with sessions.begin() as db:
        config=ledger.record(db,"yandex/10","control","start").data
        user=rows(db,User)[0]
        for p in [post("old",now-timedelta(days=2)),post("opening",now),post("new",now+timedelta(seconds=1))]:
            apply_post(db,user,"yandex/10",config,p)
            apply_post(db,user,"yandex/10",config,p)
        orders=rows(db,Order)
        assert len(orders)==1 and orders[0].sync_source=="yandex"
        assert not rows(db,OzonRecord)
        assert inventory.stock(db,1)["available"]==99
        for t in [transaction("a","old","1000"),transaction("b","new","1000"),transaction("c","new","-250","Удержание")]:
            ledger.save(db,"yandex/10","transaction",t["transactionId"],t)
        db.flush()
        excluded,pending=sync.reconcile(db,"yandex/10",config)
        assert excluded==100000 and not pending
        db.flush()
        entry,=economics.calculate(db)[0]
        assert entry["revenue"]-entry["fees"]==75000
        ledger.save(db,"yandex/10","transaction","c",transaction("c","new","-270","Удержание"))
        db.flush()
        sync.reconcile(db,"yandex/10",config)
        db.flush()
        assert ledger.record(db,"yandex/10","control","net").data=={str(orders[0].id):73000}
        ret={"id":"ret","number":"old","offer":"bag","sku":"bag","qty":1,
             "date":(now+timedelta(seconds=2)).isoformat(),"destination":"fbo"}
        apply_return(db,user,"yandex/10",config,ret)
        apply_return(db,user,"yandex/10",config,ret)
        apply_post(db,user,"yandex/10",config,post("resale",now+timedelta(seconds=3),scheme="fbo"))
        assert len(rows(db,Order))==1
        assert ledger.record(db,"yandex/10","stock",1).data=={"fbs":0,"fbo":0}
    assert client.get("/api/integrations/yandex/accounting",headers=admin).json()["shops"][0]["active"]
    assert cmd(client,admin,"order.return",{"id":orders[0].id,"destination":"OWN_WAREHOUSE"}).status_code==422


def test_mixed_money_excludes_old_share(setup,monkeypatch):
    _,_,sessions,now=prepare(setup,monkeypatch)
    with sessions.begin() as db:
        config=ledger.record(db,"yandex/10","control","start").data
        apply_post(db,rows(db,User)[0],"yandex/10",config,post("mixed",now,2))
        t=transaction("x","mixed","1900")
        ledger.save(db,"yandex/10","transaction","x",t)
        db.flush()
        excluded,pending=sync.reconcile(db,"yandex/10",config)
        assert excluded == 95000 and not pending
        assert list(ledger.record(db,"yandex/10","control","net").data.values()) == [95000]


def test_mixed_partial_return_prefers_new_and_resale_is_tracked(setup, monkeypatch):
    _, _, sessions, now = prepare(setup, monkeypatch)
    with sessions.begin() as db:
        config = ledger.record(db, "yandex/10", "control", "start").data
        user = rows(db, User)[0]
        apply_post(db, user, "yandex/10", config, post("mixed", now, 2))
        ret = {"id":"partial", "number":"mixed", "offer":"bag", "sku":"bag", "qty":1,
               "date":(now+timedelta(seconds=1)).isoformat(), "destination":"fbo"}
        apply_return(db, user, "yandex/10", config, ret)
        apply_return(db, user, "yandex/10", config, ret)
        assert ledger.record(db, "yandex/10", "stock", 1).data == {"fbs":0, "fbo":0}
        assert rows(db, Order)[0].internal_status == "RETURNED"
        apply_post(db, user, "yandex/10", config,
                   post("new-resale", now+timedelta(seconds=2), scheme="fbo"))
        assert len(rows(db, Order)) == 2
        assert inventory.stock(db, 1)["available"] == 99


def test_two_new_units_financial_rows_are_counted_once(setup, monkeypatch):
    _, _, sessions, now = prepare(setup, monkeypatch)
    with sessions.begin() as db:
        config = ledger.record(db, "yandex/10", "control", "start").data
        user = rows(db, User)[0]
        apply_post(db, user, "yandex/10", config, post("opening", now))
        apply_post(db, user, "yandex/10", config, post("two-new", now+timedelta(seconds=1), 2))
        for ref in ("unit-a", "unit-b"):
            ledger.save(db, "yandex/10", "transaction", ref, transaction(ref, "two-new", "1000"))
        db.flush()
        excluded, pending = sync.reconcile(db, "yandex/10", config)
        assert excluded == 0 and not pending
        assert sorted(ledger.record(db, "yandex/10", "control", "net").data.values()) == [100000, 100000]
        assert len(rows(db, Order)) == 2


def test_general_advertising_only_changes_business_total(setup, monkeypatch):
    _, _, sessions, now = prepare(setup, monkeypatch)
    day = (now.astimezone(sync.TZ) + timedelta(days=1)).date().isoformat()
    with sessions.begin() as db:
        ledger.save(db, "yandex-business/20", "points", day[:7], {
            "general":[{"date":day, "minor":-12345}], "summary":{"net":0}})
        db.flush()
        start, end = now, now+timedelta(days=2)
        report = economics.report(db, start, end)
        assert report["total"]["yandex_general_expenses"] == 12345
        assert report["total"]["profit"] == 0
        assert report["total"]["net_profit"] == -12345
        assert report["total"]["proceeds"] == -12345
        assert report["total"]["proceeds_margin"] is None
        assert not report["groups"]["product_id"]
        assert economics.report(db, now-timedelta(days=30), now)["total"]["yandex_general_expenses"] == 0


def test_mixed_return_service_refund_follows_returned_new_unit(setup, monkeypatch):
    _, _, sessions, now = prepare(setup, monkeypatch)
    with sessions.begin() as db:
        config = ledger.record(db, "yandex/10", "control", "start").data
        user = rows(db, User)[0]
        apply_post(db, user, "yandex/10", config, post("mixed-refund", now, 2))
        apply_return(db, user, "yandex/10", config, {
            "id":"r", "number":"mixed-refund", "offer":"bag", "sku":"bag", "qty":1,
            "date":(now+timedelta(seconds=1)).isoformat(), "destination":"fbo"})
        t = transaction("refund-service", "mixed-refund", "100", "Возврат списания")
        t["transactionSource"] = "Возврат скидки за участие в совместных акциях"
        ledger.save(db, "yandex/10", "transaction", "refund-service", t)
        db.flush()
        excluded, pending = sync.reconcile(db, "yandex/10", config)
        assert not pending
        assert excluded == 0
        assert list(ledger.record(db, "yandex/10", "control", "net").data.values()) == [10000]


def test_feed_reads_new_pagination_names_and_fails_on_cycle(monkeypatch):
    calls=[]
    def request(method,path,params,body):
        calls.append(dict(params))
        return {"result":{"orders":[{"id":1}],"paging":{"nextPageToken":"repeat"}}}
    monkeypatch.setattr(feed,"request",request)
    with pytest.raises(ValueError,match="повторил страницу"):
        list(feed.postings(10,{"dateFrom":"2026-11-01"}))
    assert calls[1]["pageToken"]=="repeat" and "page_token" not in calls[1]


@pytest.mark.parametrize("status", ["READY_FOR_PICKUP", "PICKED", "RECEIVED_ON_FULFILLMENT"])
def test_return_feed_never_restocks_before_seller_inspection(monkeypatch, status):
    monkeypatch.setattr(feed, "pages", lambda *a, **k: iter([{
        "id":12,"orderId":34,"shipmentStatus":status,"creationDate":"2026-11-01T12:00:00+03:00",
        "items":[{"shopSku":"bag","count":1,"instances":[{"status":status,"stockType":"FIT"}]}]}]))
    result, = feed.returns(10,"2026-11-01","2026-11-02")
    assert result["number"] == "34"
    assert result["destination"] is None and result["final"] is False


def test_report_archive_privacy_and_unknown_sign():
    buffer=io.BytesIO()
    with zipfile.ZipFile(buffer,"w") as z:
        z.writestr("transaction_date.json",json.dumps([{**transaction("t","1","120"),"inn":"private"}]))
    parsed=reports.parse_archive(buffer.getvalue())
    assert "inn" not in parsed[0]
    assert reports.charge(parsed[0])["minor"]==12000
    assert reports.charge(transaction("t","1","20","Удержание"))["minor"]==2000
    assert reports.charge(transaction("t","1","-20","Удержание"))["minor"] == -2000
    assert reports.charge(transaction("t","1","-83536.44","Списание"))["minor"] == -8353644
    assert reports.charge(transaction("t","1","1450.44","Возврат списания"))["minor"] == 145044
    assert reports.charge(transaction("t","1","-4578.68","Корректировка удержания"))["minor"] == -457868
    with pytest.raises(ValueError):
        reports.charge(transaction("t","1","20","Неизвестно"))


def test_worker_no_effect_before_start_and_two_phase_report(setup,monkeypatch):
    client,admin,sessions,now=prepare(setup,monkeypatch)
    events=[post("opening",now),post("new",now+timedelta(seconds=1))]
    monkeypatch.setattr(sync,"gather",lambda *a:(events,[],[]))
    monkeypatch.setattr(reports,"generate",lambda *a:"job")
    monkeypatch.setattr(reports,"collect",lambda *a:[{**transaction("t","new","800"),
        "transactionDate":now.astimezone(sync.TZ).date().isoformat()}])
    sync.sync()
    with sessions() as db:
        assert ledger.record(db,"yandex/10","control","report").data["id"]=="job"
        assert len(rows(db,Order))==1
    sync.sync()
    sync.sync()
    sync.sync()
    with sessions() as db:
        assert len(rows(db,Order))==1
        assert len(rows(db,YandexRecord,kind="transaction"))==1
        net=ledger.record(db,"yandex/10","control","net").data
        assert list(net.values())==[80000]


def test_complete_window_replaces_missing_id_rows_and_late_corrections(setup,monkeypatch):
    _,_,sessions,now=prepare(setup,monkeypatch)
    monkeypatch.setattr(sync,"gather",lambda *a:([post("opening",now),post("new",now+timedelta(seconds=1))],[],[]))
    monkeypatch.setattr(reports,"generate",lambda *a:"job")
    day=now.astimezone(sync.TZ).date().isoformat()
    raw=[{**transaction(None,"new","800"),"transactionDate":day},
         {**transaction(None,"new","-20","Удержание"),"transactionDate":day}]
    monkeypatch.setattr(reports,"collect",lambda *a:raw)
    for _ in range(4): sync.tick("yandex/10")
    with sessions() as db:
        assert len(rows(db,YandexRecord,kind="transaction"))==2
        assert list(ledger.record(db,"yandex/10","control","net").data.values())==[78000]
    raw[1]={**raw[1],"transactionSum":"-30"}
    for _ in range(2): sync.tick("yandex/10")
    with sessions() as db:
        assert len(rows(db,YandexRecord,kind="transaction"))==2
        assert list(ledger.record(db,"yandex/10","control","net").data.values())==[77000]


def test_new_return_resale_keeps_cost_and_financial_history(setup,monkeypatch):
    _,_,sessions,now=prepare(setup,monkeypatch)
    with sessions.begin() as db:
        config=ledger.record(db,"yandex/10","control","start").data
        user=rows(db,User)[0]
        apply_post(db,user,"yandex/10",config,post("opening",now))
        apply_post(db,user,"yandex/10",config,post("first",now+timedelta(seconds=1)))
        ret={"id":"r1","number":"first","offer":"bag","sku":"bag","qty":1,
             "date":(now+timedelta(seconds=2)).isoformat(),"destination":"fbo"}
        apply_return(db,user,"yandex/10",config,ret)
        apply_return(db,user,"yandex/10",config,ret)
        apply_post(db,user,"yandex/10",config,post("resale",now+timedelta(seconds=3),scheme="fbo"))
        for ref,number,amount,kind in [('a','first','1000','Начисление'),
                ('b','first','-1000','Возврат'),('c','first','-80','Удержание'),
                ('d','resale','1000','Начисление'),('e','resale','-200','Удержание')]:
            ledger.save(db,"yandex/10","transaction",ref,transaction(ref,number,amount,kind))
        db.flush()
        excluded,pending=sync.reconcile(db,"yandex/10",config)
        assert not excluded and not pending
        db.flush()
        assert sorted(ledger.record(db,"yandex/10","control","net").data.values())==[-8000,80000]
        assert sorted(o.internal_status for o in rows(db,Order))==['BOUGHT','RETURNED']
        assert inventory.stock(db,1)['available']==99


def test_monthly_report_visible_after_poll_and_legacy_result_preserved(setup,monkeypatch):
    client,admin,sessions,_=prepare(setup,monkeypatch)
    old={'month':'2026-09','general_minor':-123,'general':[],'summary':{}}
    with sessions.begin() as db:
        db.add(OzonRecord(client='yandex-business/20',kind='points',ref='2026-09',data=old))
    monkeypatch.setattr(reports,'generate_points',lambda *a:'points-job')
    monkeypatch.setattr(reports,'collect',lambda *a:[{**transaction(None,'','-792','Списание'),
        'transactionSource':'Скидка за участие в совместных акциях','offerOrServiceName':'Буст показов'}])
    body={'campaign':10,'month':'2026-10'}
    assert client.post('/api/integrations/yandex/points',headers=admin,json=body).json()['waiting']
    assert not client.post('/api/integrations/yandex/points',headers=admin,json=body).json()['waiting']
    result=client.get('/api/integrations/yandex/accounting',headers=admin).json()['shops'][0]['points_reports']
    assert {r['month'] for r in result}=={'2026-09','2026-10'}
    assert next(r for r in result if r['month']=='2026-10')['general_minor']==-79200
    with sessions() as db:
        assert ledger.record(db,'yandex-business/20','points','2026-10') is not None
        assert not rows(db,OzonRecord,client='yandex-business/20',ref='2026-10')


def test_links_owned_and_locked_after_start(setup,monkeypatch):
    client,admin,sessions,now=prepare(setup,monkeypatch)
    with sessions.begin() as db:
        from api.db.models import Product
        with pytest.raises(ValueError,match="зафиксированы"):
            ledger.links(db,rows(db,User)[0],db.get(Product,1),[])
    assert client.get("/api/integrations/yandex/accounting").status_code==401


def test_cancel_before_dispatch_never_requires_or_consumes_new_stock(setup,monkeypatch):
    _,_,sessions,now=prepare(setup,monkeypatch)
    with sessions.begin() as db:
        config=ledger.record(db,"yandex/10","control","start").data
        p={**post("cancelled",now,2),"status":"cancelled","after_ship":False}
        apply_post(db,rows(db,User)[0],"yandex/10",config,p)
        apply_post(db,rows(db,User)[0],"yandex/10",config,p)
        order,=rows(db,Order)
        assert order.internal_status=="CANCELLED" and order.shipped_at is None
        assert inventory.stock(db,1)["available"]==100
        assert ledger.record(db,"yandex/10","stock",1).data["fbs"]==1
