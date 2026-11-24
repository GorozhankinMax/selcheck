from datetime import timedelta
from api.services import yandex_sync
from api.services.marketplace_status import recent_orders
from api.services import ozon_accounting as ledger
from api.services.common import rows
from api.db.models import User
from test_api import setup
from test_yandex_accounting import prepare, post


def test_business_order_uses_order_id_and_exact_timestamp(monkeypatch):
    raw={'id':64578143683,'creationDate':'2026-11-15','status':'PROCESSING','currency':'RUR',
         'items':[{'shopSku':'bag','count':1,'prices':[{'type':'BUYER','costPerItem':2990}]}]}
    monkeypatch.setattr(yandex_sync.feed,'postings',lambda *a:[raw])
    monkeypatch.setattr(yandex_sync.feed,'returns',lambda *a:[])
    monkeypatch.setattr(yandex_sync.feed,'pages',lambda *a:[{
        'orderId':64578143683,'campaignId':10,'creationDate':'2026-11-15T07:03:30.342+03:00'}])
    posts,returns,errors=yandex_sync.gather({'campaign':10,'business':20,'model':'FBS'},'2026-11-14','2026-11-15',set())
    assert not errors and not returns
    assert posts[0]['number']=='64578143683'
    assert posts[0]['date']=='2026-11-15T07:03:30.342000+03:00'
    assert posts[0]['items'][0]['quantity']==1


def test_historical_order_requests_explicit_creation_dates(monkeypatch):
    raw = {'id':123,'creationDate':'2026-10-03','status':'DELIVERED','currency':'RUR',
           'items':[{'shopSku':'bag','count':1,'prices':[{'type':'BUYER','costPerItem':2990}]}]}
    monkeypatch.setattr(yandex_sync.feed,'postings',lambda *a:[raw])
    monkeypatch.setattr(yandex_sync.feed,'returns',lambda *a:[])
    def pages(method, path, key, params, body):
        assert body['dates'] == {'creationDateFrom':'2026-10-03','creationDateTo':'2026-10-04'}
        return [{'orderId':123,'campaignId':10,'creationDate':'2026-10-03T12:00:00+03:00'}]
    monkeypatch.setattr(yandex_sync.feed,'pages',pages)
    posts, _, errors = yandex_sync.gather({'campaign':10,'business':20,'model':'FBS'},'2026-11-22','2026-11-24',set())
    assert not errors
    assert posts[0]['date'] == '2026-10-03T12:00:00+03:00'


def test_recent_orders_include_old_and_pending_without_guessing(setup,monkeypatch):
    _,_,sessions,now=prepare(setup,monkeypatch)
    with sessions.begin() as db:
        config=ledger.record(db,'yandex/10','control','start').data
        user=rows(db,User)[0]
        ledger.apply_post(db,user,'yandex/10',config,post('old',now))
        ledger.apply_post(db,user,'yandex/10',config,post('new',now+timedelta(seconds=1)))
        ledger.save(db,'yandex/10','event_post','waiting',post('waiting',now+timedelta(seconds=2),qty=2))
        result=recent_orders(db,'yandex/10')
        assert [r['number'] for r in result]==['waiting','new','old']
        assert result[0]['processed'] is False
        assert result[0]['items'][0]['quantity']==2
        assert result[0]['items'][0]['old'] is None
        assert result[1]['items'][0]['new']==1
        assert result[2]['items'][0]['old']==1
        assert len(recent_orders(db,'yandex/10',limit=1))==1
