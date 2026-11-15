from test_api import setup
from api import yandex_routes
from api.db.models import YandexRecord
from api.services import ozon_accounting as ledger
from api.services.common import rows


def test_discovers_missing_shop_without_start_or_stock_changes(setup,monkeypatch):
    client,admin,member,sessions=setup
    monkeypatch.setattr(yandex_routes,'Session',sessions)
    seen=[]
    def pages(*args):
        seen.append(args)
        for ident,name in [(10,'Berzarina'),(96299994,'TverMax')]:
            yield {'id':ident,'domain':name,'business':{'id':20},'placementType':'FBS'}
        yield {'id':30,'domain':'Unsupported','business':{'id':20},'placementType':'DBS'}
    monkeypatch.setattr(yandex_routes.feed,'pages',pages)
    saved={'campaign':10,'business':20,'model':'FBS','name':'Existing'}
    with sessions.begin() as db:
        ledger.save(db,'yandex/10','control','config',saved)
        ledger.save(db,'yandex/10','control','start',{'opening':{},'actor':1})
        ledger.save(db,'yandex/10','stock',1,{'fbs':35,'fbo':0})
    assert client.post('/api/integrations/yandex/shops/refresh',headers=member).status_code==403
    assert not seen
    for _ in range(2):
        assert client.post('/api/integrations/yandex/shops/refresh',headers=admin).status_code==200
    with sessions() as db:
        assert ledger.record(db,'yandex/96299994','control','config').data['name']=='TverMax'
        assert not ledger.record(db,'yandex/96299994','control','start')
        assert ledger.record(db,'yandex/10','control','config').data==saved
        assert ledger.record(db,'yandex/10','stock',1).data['fbs']==35
        assert len(rows(db,YandexRecord,kind='control',ref='config'))==2


def test_failed_discovery_does_not_save_partial_pages(setup,monkeypatch):
    from fastapi import HTTPException
    client,admin,_,sessions=setup
    monkeypatch.setattr(yandex_routes,'Session',sessions)
    def pages(*args):
        yield {'id':10,'domain':'First','business':{'id':20},'placementType':'FBS'}
        raise HTTPException(502,'Unavailable')
    monkeypatch.setattr(yandex_routes.feed,'pages',pages)
    assert client.post('/api/integrations/yandex/shops/refresh',headers=admin).status_code==502
    with sessions() as db:
        assert not rows(db,YandexRecord,kind='control',ref='config')
