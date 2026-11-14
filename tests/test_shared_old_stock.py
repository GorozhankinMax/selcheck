from datetime import timedelta
import pytest
from api.db.models import OzonLink, YandexLink, Order, User
from api.services import ozon_accounting as ledger, old_stock
from api.services.common import stamp, rows
from test_api import setup, cmd
from test_yandex_accounting import post

@pytest.mark.parametrize('first', ['ozon','yandex'])
def test_shared_pool_sales_returns_and_second_shop(setup, monkeypatch, first):
    client,admin,member,sessions=setup
    monkeypatch.setenv('OZON_CLIENT_ID','store')
    monkeypatch.setenv('OZON_API_KEY','test')
    monkeypatch.setattr('api.adapters.ozon_stock.available_fbo',lambda offers:{o:3 for o in offers})
    now=stamp()
    with sessions.begin() as db:
        db.add(OzonLink(product_id=1,client_id='store',external_id=555,offer_id='bag'))
        db.add(YandexLink(product_id=1,business_id=20,offer_id='bag'))
        for campaign in (10,11):
            ledger.save(db,f'yandex/{campaign}','control','config',{'campaign':campaign,'business':20,'model':'FBS','name':'Market'})
    def start_ozon():
        assert cmd(client,admin,'ozon.opening.save',{'product_id':1,'as_of':now.isoformat(),'fbs':2,'fbo':99}).status_code==200
        assert cmd(client,admin,'ozon.start',{}).status_code==200
    def start_yandex(campaign=10):
        assert cmd(client,admin,'yandex.opening.save',{'campaign':campaign,'product_id':1,'as_of':stamp().isoformat(),'fbs':2,'fbo':0}).status_code==200
        assert cmd(client,admin,'yandex.start',{'campaign':campaign,'confirmed':True}).status_code==200
    if first=='ozon':start_ozon()
    else:start_yandex()
    # A sale can consume stock before the other integration is activated.
    first_client='store' if first=='ozon' else 'yandex/10'
    with sessions.begin() as db:
        config=ledger.record(db,first_client,'control','start').data
        when=stamp(config['opening']['1']['as_of'])+timedelta(seconds=1)
        user=rows(db,User)[0]
        ledger.apply_post(db,user,first_client,config,post('first',when))
        assert old_stock.get_pool(db,1).value['quantity']==1
    if first=='ozon':start_yandex()
    else:start_ozon()
    start_yandex(11)
    with sessions.begin() as db:
        user=rows(db,User)[0]
        assert old_stock.get_pool(db,1).value['quantity']==1
        assert old_stock.get_pool(db,1).value['initial']==2
        configs={c:ledger.record(db,c,'control','start').data for c in ['store','yandex/10','yandex/11']}
        assert len({c['opening']['1']['as_of'] for c in configs.values()})==1
        later=stamp()+timedelta(seconds=10)
        ledger.apply_post(db,user,'yandex/11',configs['yandex/11'],post('second',later))
        ledger.apply_post(db,user,'store',configs['store'],post('new',later))
        assert len(rows(db,Order))==1
        assert old_stock.get_pool(db,1).value['quantity']==0
        assert ledger.record(db,'store','stock',1).data['fbo']==3
        ret={'id':'return-old','number':'second','offer':'bag','sku':'bag','qty':1,'destination':'fbs','date':later.isoformat()}
        ledger.apply_return(db,user,'yandex/11',configs['yandex/11'],ret)
        ledger.apply_return(db,user,'yandex/11',configs['yandex/11'],ret)
        assert old_stock.get_pool(db,1).value['quantity']==1
        ledger.apply_post(db,user,'store',configs['store'],post('resold-old',later))
        assert old_stock.get_pool(db,1).value['quantity']==0
        assert len(rows(db,Order))==1
        ledger.apply_return(db,user,'store',configs['store'],{**ret,'id':'return-new','number':'new'})
        assert old_stock.get_pool(db,1).value['quantity']==0
        for c in configs:
            assert ledger.record(db,c,'stock',1).data['fbs']==0
        # FBO has its own pool and doesn't consume the common own-warehouse stock.
        ledger.apply_post(db,user,'store',configs['store'],post('fbo-old',later,scheme='fbo'))
        assert ledger.record(db,'store','stock',1).data['fbo']==2
        assert old_stock.get_pool(db,1).value['quantity']==0

def test_existing_separate_accounting_is_not_silently_merged(setup):
    _,_,_,sessions=setup
    with sessions.begin() as db:
        ledger.save(db,'store','control','start',{'opening':{'1':{'as_of':stamp().isoformat()}}})
    with sessions.begin() as db:
        with pytest.raises(ValueError):
            old_stock.initialize(db,1,10,stamp())
        assert old_stock.get_pool(db,1) is None
