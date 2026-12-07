from datetime import timedelta
import pytest
from test_api import setup,cmd
from test_yandex_accounting import prepare,post
from test_accounting_regressions import prepare_ozon
from api.services import ozon_accounting as ledger,return_inbox,inventory
from api.services.common import stamp,rows
from api.db.models import User,Movement


def queue(db,client,now,source='yandex'):
    config=ledger.record(db,client,'control','start').data
    user=rows(db,User)[0]
    ledger.apply_post(db,user,client,config,post('original',now))
    event={'id':'r/bag','number':'original','offer':'bag','sku':'bag','qty':1,
        'date':now.isoformat(),'destination':None,'final':False,
        'label':'READY_FOR_PICKUP' if source=='yandex' else 'В пункте выдачи'}
    ledger.save(db,client,'event_return','r/bag',event)
    ledger.save(db,client,'control','progress',{'issues':[{'ref':'r/bag','return':True,'message':'Требуется прием'}]})
    return event


@pytest.mark.parametrize('source',['ozon','yandex'])
def test_home_receipt_restocks_old_once_and_disappears(setup,monkeypatch,source):
    if source=='yandex':
        client,admin,sessions,now=prepare(setup,monkeypatch);name='yandex/10'
    else:
        client,admin,_,sessions=prepare_ozon(setup,monkeypatch);now=stamp();name='store'
    with sessions.begin() as db:queue(db,name,now,source)
    inbox=client.get('/api/returns',headers=admin).json()['items']
    assert len(inbox)==1 and inbox[0]['ready'] and inbox[0]['quantity']==1
    assert client.get('/api/state',headers=admin).json()['return_inbox']==inbox
    body={'client':name,'ref':'r/bag','received':True,'destination':'fbs','date':stamp().isoformat()}
    assert cmd(client,admin,'marketplace.return.receive',{**body,'received':False}).status_code==422
    assert cmd(client,admin,'marketplace.return.receive',{**body,'destination':'fbo'}).status_code==422
    assert cmd(client,admin,'marketplace.return.receive',body,key='home-return-receipt').status_code==200
    assert cmd(client,admin,'marketplace.return.receive',body,key='home-return-receipt').status_code==200
    assert cmd(client,admin,'marketplace.return.receive',body).status_code==422
    assert client.get('/api/returns',headers=admin).json()['items']==[]
    with sessions() as db:
        assert ledger.record(db,name,'stock',1).data['fbs']==1
        assert ledger.record(db,name,'returned','r/bag')
        assert inventory.stock(db,1)['available']==100


def test_home_return_permissions_and_defective_new_stock(setup,monkeypatch):
    client,admin,sessions,now=prepare(setup,monkeypatch)
    with sessions.begin() as db:
        from api.services import old_stock
        old_stock.adjust(db,1,-1)
        queue(db,'yandex/10',now+timedelta(seconds=1))
    # Dates are explicit; receiving a future-dated source event is not required.
    body={'client':'yandex/10','ref':'r/bag','received':True,'destination':'defect','date':stamp().isoformat()}
    assert client.get('/api/returns').status_code==401
    member=setup[2]
    assert cmd(client,member,'marketplace.return.receive',body).status_code==403
    assert cmd(client,admin,'marketplace.return.receive',body).status_code==200
    with sessions() as db:
        assert inventory.stock(db,1)['available']==99
        assert inventory.stock(db,1)['DEFECTIVE']==1
        assert ledger.record(db,'yandex/10','stock',1).data['fbs']==0
    assert client.get('/api/returns',headers=admin).json()['items']==[]


def test_automatic_fbo_returns_not_offered_for_pickup(setup,monkeypatch):
    client,admin,_,sessions=prepare_ozon(setup,monkeypatch)
    with sessions.begin() as db:
        event=queue(db,'store',stamp(),'ozon')
        ledger.save(db,'store','event_return','r/bag',{**event,'destination':'fbo','final':True})
    assert not client.get('/api/returns',headers=admin).json()['items']

@pytest.mark.parametrize('source',['ozon','yandex'])
def test_new_saleable_return_increases_visible_stock_once(setup,monkeypatch,source):
    if source=='yandex':
        client,admin,sessions,now=prepare(setup,monkeypatch);name='yandex/10'
    else:
        client,admin,_,sessions=prepare_ozon(setup,monkeypatch);now=stamp();name='store'
    with sessions.begin() as db:
        from api.services import old_stock
        old_stock.adjust(db,1,-1)
        queue(db,name,stamp()+timedelta(seconds=1),source)
    assert client.get('/api/state',headers=admin).json()['products'][0]['stock']['own_available_total']==99
    body={'client':name,'ref':'r/bag','received':True,'destination':'fbs','date':stamp().isoformat()}
    assert cmd(client,admin,'marketplace.return.receive',body,key='new-return-unique-key').status_code==200
    assert cmd(client,admin,'marketplace.return.receive',body,key='new-return-unique-key').status_code==200
    stock=client.get('/api/state',headers=admin).json()['products'][0]['stock']
    assert stock['available']==stock['own_available_total']==100
    assert stock['legacy_own']==0


@pytest.mark.parametrize('source',['ozon','yandex'])
def test_old_return_is_in_visible_total_without_new_batch_cost(setup,monkeypatch,source):
    if source=='yandex':
        client,admin,sessions,now=prepare(setup,monkeypatch);name='yandex/10'
    else:
        client,admin,_,sessions=prepare_ozon(setup,monkeypatch);now=stamp();name='store'
    with sessions.begin() as db:queue(db,name,now,source)
    before=client.get('/api/state',headers=admin).json()['products'][0]['stock']
    body={'client':name,'ref':'r/bag','received':True,'destination':'fbs','date':stamp().isoformat()}
    assert cmd(client,admin,'marketplace.return.receive',body).status_code==200
    after=client.get('/api/state',headers=admin).json()['products'][0]['stock']
    assert after['own_available_total']==before['own_available_total']+1
    assert after['available_total']==before['available_total']+1
    assert after['legacy_own']==1
    assert after['available']==before['available']==100


@pytest.mark.parametrize('label',['IN_TRANSIT','CREATED','ReturnedToOzon','ожидает отправки','на складе ozon','неизвестный статус'])
def test_only_pickup_points_are_in_home_queue(setup,monkeypatch,label):
    client,admin,sessions,now=prepare(setup,monkeypatch)
    with sessions.begin() as db:
        event=queue(db,'yandex/10',now)
        ledger.save(db,'yandex/10','event_return','r/bag',{**event,'label':label})
    assert client.get('/api/returns',headers=admin).json()['items']==[]
    body={'client':'yandex/10','ref':'r/bag','received':True,'destination':'fbs','date':stamp().isoformat()}
    assert cmd(client,admin,'marketplace.return.receive',body).status_code==422

@pytest.mark.parametrize('label,status,visible',[
 ('ожидает отправки',None,False),('в пути',None,False),
 ('на складе ozon','ReturnedToOzon',False),('в пункте выдачи','ArrivedAtReturnPlace',True)])
def test_ozon_pickup_filter(setup,monkeypatch,label,status,visible):
    client,admin,_,sessions=prepare_ozon(setup,monkeypatch)
    with sessions.begin() as db:
        event=queue(db,'store',stamp(),'ozon')
        ledger.save(db,'store','event_return','r/bag',{**event,'label':label,'pickup_status':status})
    assert bool(client.get('/api/returns',headers=admin).json()['items'])==visible


@pytest.mark.parametrize('old',[True,False])
def test_yandex_picked_return_remains_visible_and_restocks_once(setup,monkeypatch,old):
    client,admin,sessions,now=prepare(setup,monkeypatch)
    with sessions.begin() as db:
        if not old:
            from api.services import old_stock
            old_stock.adjust(db,1,-1)
        event=queue(db,'yandex/10',now+timedelta(seconds=1))
    before=client.get('/api/state',headers=admin).json()['products'][0]['stock']
    with sessions.begin() as db:
        ledger.save(db,'yandex/10','event_return','r/bag',{**event,'label':'PICKED'})
    inbox=client.get('/api/returns',headers=admin).json()['items']
    assert len(inbox)==1 and inbox[0]['collected'] and not inbox[0]['ready']
    assert client.get('/api/state',headers=admin).json()['products'][0]['stock']==before
    body={'client':'yandex/10','ref':'r/bag','received':True,'destination':'fbs','date':stamp().isoformat()}
    assert cmd(client,admin,'marketplace.return.receive',body,key='picked-receipt-key').status_code==200
    assert cmd(client,admin,'marketplace.return.receive',body,key='picked-receipt-key').status_code==200
    after=client.get('/api/state',headers=admin).json()['products'][0]['stock']
    assert after['own_available_total']==before['own_available_total']+1
    assert after['legacy_own']==before['legacy_own']+(1 if old else 0)
    assert after['OWN_WAREHOUSE']==before['OWN_WAREHOUSE']+(0 if old else 1)
    assert client.get('/api/returns',headers=admin).json()['items']==[]
