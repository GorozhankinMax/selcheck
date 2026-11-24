"""Isolated audit probes: expected correct behavior, no production writes."""
from datetime import timedelta
from fastapi import HTTPException
from test_api import setup
from test_yandex_accounting import prepare, post
from api.services import yandex_sync as sync
from api.services import ozon_accounting as ledger
from api.services.common import rows
from api.db.models import User
from test_api import cmd
from api.db.models import OzonLink, Integration
from api.services import ozon_sync, economics
from api.services.common import stamp


def prepare_ozon(setup, monkeypatch):
    client, admin, member, sessions = setup
    monkeypatch.setenv('OZON_CLIENT_ID','store')
    monkeypatch.setenv('OZON_API_KEY','test')
    monkeypatch.setattr(ozon_sync,'Session',sessions)
    monkeypatch.setattr('api.adapters.ozon_stock.available_fbo',lambda offers:{o:0 for o in offers})
    with sessions.begin() as db:
        db.add(OzonLink(product_id=1,client_id='store',external_id=555,offer_id='bag'))
    assert cmd(client,admin,'ozon.opening.save',{'product_id':1,'as_of':stamp().isoformat(),'fbs':1,'fbo':0}).status_code==200
    assert cmd(client,admin,'ozon.start',{}).status_code==200
    return client,admin,member,sessions


def test_pending_yandex_return_does_not_block_available_own_stock(setup, monkeypatch):
    _, _, sessions, now = prepare(setup, monkeypatch)
    ret = {'id':'pending','number':'historical','offer':'bag','sku':'bag','qty':1,
           'date':now.isoformat(),'destination':None,'final':False}
    monkeypatch.setattr(sync,'gather',lambda *a:([post('later',now+timedelta(seconds=1))],[ret],[]))
    monkeypatch.setattr(sync.reports,'generate',lambda *a:'job')
    sync.tick('yandex/10')
    with sessions() as db:
        assert ledger.record(db,'yandex/10','posting','later') is not None
        assert ledger.record(db,'yandex/10','stock',1).data['fbs'] == 0


def test_yandex_report_outage_does_not_block_order_import(setup, monkeypatch):
    _, _, sessions, now = prepare(setup, monkeypatch)
    monkeypatch.setattr(sync,'gather',lambda *a:([post('later',now)],[],[]))
    def unavailable(*a):
        raise HTTPException(429,'Report throttled')
    monkeypatch.setattr(sync.reports,'generate',unavailable)
    monkeypatch.setattr(sync,'points_tick',lambda *a:None)
    sync.sync()
    with sessions() as db:
        assert ledger.record(db,'yandex/10','posting','later') is not None


def test_ozon_partial_finance_not_treated_as_complete(setup, monkeypatch):
    _, _, sessions, now = prepare(setup, monkeypatch)
    with sessions.begin() as db:
        config=ledger.record(db,'yandex/10','control','start').data
        user=rows(db,User)[0]
        ledger.apply_post(db,user,'yandex/10',config,post('old',now))
        ledger.apply_post(db,user,'yandex/10',config,post('new',now+timedelta(seconds=1)))
        charges=[{'number':'new','kind':'POSTING','skus':['bag'],'minor':100000,'currency':'RUB'},
                 {'number':'new','kind':'POSTING','skus':['unknown'],'minor':-10000,'currency':'RUB'}]
        net,excluded,pending=ledger.distribute(db,'yandex/10',charges,'2026-11-24')
        assert pending
        assert not net, 'Partial proceeds must not be presented as a confirmed net'


def test_ozon_finance_outage_imports_orders_and_retries_same_day(setup,monkeypatch):
    _,_,_,sessions=prepare_ozon(setup,monkeypatch)
    now=stamp()
    monkeypatch.setattr(ozon_sync.feed,'postings',lambda *a:[post('fresh',now)])
    monkeypatch.setattr(ozon_sync.feed,'returns_since',lambda *a:[])
    def unavailable(*a): raise HTTPException(429,'throttled')
    monkeypatch.setattr(ozon_sync.feed,'daily',unavailable)
    ozon_sync.sync()
    with sessions() as db:
        assert ledger.record(db,'store','posting','fresh')
        assert ledger.record(db,'store','stock',1).data['fbs']==0
        assert ledger.record(db,'store','control','progress').data['finance_error']
        assert db.get(Integration,('ozon','orders')).status=='CONNECTED'
        assert db.get(Integration,('ozon','finance')).status=='ERROR'
        assert not ledger.record(db,'store','day',now.astimezone(ozon_sync.ZoneInfo('Europe/Moscow')).date().isoformat())
    monkeypatch.setattr(ozon_sync.feed,'daily',lambda *a:[])
    ozon_sync.sync()
    with sessions() as db:
        assert ledger.record(db,'store','stock',1).data['fbs']==0
        assert ledger.record(db,'store','control','progress').data['finance_error'] is None


def test_ozon_general_expenses_once_and_partial_money_across_days(setup,monkeypatch):
    _,_,_,sessions=prepare_ozon(setup,monkeypatch)
    now=stamp()
    with sessions.begin() as db:
        control=ledger.record(db,'store','control','start')
        config=control.data
        config={**config,'opening':{'1':{**config['opening']['1'],'as_of':(now-timedelta(days=3)).isoformat()}}}
        control.data=config
        user=rows(db,User)[0]
        ledger.apply_post(db,user,'store',config,post('old',now))
        ledger.apply_post(db,user,'store',config,post('new',now+timedelta(seconds=1)))
        fee={'number':'new','kind':'POSTING','skus':['bag'],'minor':100000,'currency':'RUB'}
        ledger.save(db,'store','day',(now-timedelta(days=1)).date().isoformat(),{'charges':[fee]})
    bad={**fee,'skus':['unknown'],'minor':-1000}
    general={'number':'advert','kind':'NON_ITEM','skus':[],'minor':-2500,'currency':'RUB'}
    monkeypatch.setattr(ozon_sync,'gather',lambda *a:([],[bad,general,general]))
    with sessions.begin() as db:
        ledger.save(db,'store','control','progress',{'next':now.astimezone(ozon_sync.ZoneInfo('Europe/Moscow')).date().isoformat()})
    ozon_sync.sync()
    with sessions() as db:
        assert ledger.record(db,'store','control','net').data=={}
        result=economics.report(db,now-timedelta(days=4),now+timedelta(days=1))
        assert result['total']['ozon_general_expenses']==5000
        assert all(x['expenses']==0 for x in economics.calculate(db)[0])
    monkeypatch.setattr(ozon_sync,'gather',lambda *a:([],None))
    ozon_sync.sync()
    with sessions() as db:
        assert economics.report(db,now-timedelta(days=4),now+timedelta(days=1))['total']['ozon_general_expenses']==5000


def test_shared_stock_correction_sets_not_adds_and_rejects_stale_or_unauthorized(setup,monkeypatch):
    client,admin,member,sessions=prepare_ozon(setup,monkeypatch)
    body={'product_id':1,'quantity':5,'expected':1}
    assert cmd(client,member,'legacy.stock.set',body).status_code==403
    assert cmd(client,admin,'legacy.stock.set',body,key='correction-test-key').status_code==200
    assert cmd(client,admin,'legacy.stock.set',body,key='correction-test-key').status_code==200
    assert cmd(client,admin,'legacy.stock.set',body).status_code==422
    with sessions() as db:
        from api.services.old_stock import get_pool
        assert get_pool(db,1).value['quantity']==5
        assert get_pool(db,1).value['initial']==1
        assert ledger.record(db,'store','stock',1).data['fbs']==5
