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
