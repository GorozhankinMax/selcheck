"""Isolated audit probes: expected correct behavior, no production writes."""
from datetime import timedelta
import pytest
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
    monkeypatch.setattr(ozon_sync.feed, "buyouts", lambda *args: [])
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

def test_two_ozon_returns_then_fbo_resale_keep_stock_and_cost(setup,monkeypatch):
    from api.services import inventory
    from api.adapters import ozon_feed as feed
    from api.db.models import Order
    _,_,_,sessions=prepare_ozon(setup,monkeypatch)
    now=stamp()
    with sessions.begin() as db:
        from api.services import old_stock
        old_stock.adjust(db,1,-1)
    def p(n,seconds,state='cancelled',scheme='fbs'):
        return {**post(n,now+timedelta(seconds=seconds),scheme=scheme),'status':state,'after_ship':state=='cancelled'}
    raw=[]
    for n,seconds in [('refusal-a',4),('refusal-b',6)]:
        raw.append({'id':n,'posting_number':n,'schema':'Fbs','product':{'sku':'bag','offer_id':'bag','quantity':1},
            'visual':{'status':{'sys_name':'ReturnedToOzon','display_name':'На складе Ozon'}},
            'logistic':{'return_date':(now+timedelta(seconds=seconds-1)).isoformat(),
                        'final_moment':(now+timedelta(seconds=seconds)).isoformat()}})
    monkeypatch.setattr(feed,'pages',lambda *a,**k:iter(raw))
    returns=list(feed.returns_since(now,now+timedelta(seconds=10)))
    assert all(r['destination']=='fbo' for r in returns)
    posts=[p('bought',1,'delivered'),p('refusal-a',2),p('refusal-b',3),p('resale',5,'delivering','fbo')]
    events=[(stamp(p['date']),0,p['number'],p) for p in posts]+[(stamp(r['date']),1,r['id'],r) for r in returns]
    events.append((now,1,'in-transit',dict(number='earlier',offer='bag',final=False,pickup_status='MovingToSeller')))
    monkeypatch.setattr(ozon_sync,'gather',lambda *a:(sorted(events,key=lambda x:x[:3]),[]))
    ozon_sync.sync();ozon_sync.sync()
    with sessions() as db:
        stock=inventory.stock(db,1)
        assert stock['available']==97
        assert stock['MARKETPLACE_WAREHOUSE']==1
        assert stock['CUSTOMER_DELIVERY']==1
        assert len(rows(db,Order))==4
        assert sorted(o.internal_status for o in rows(db,Order))==['BOUGHT','DELIVERY','RETURNED','RETURNED']
        assert [x['ref'] for x in ledger.record(db,'store','control','progress').data['issues']]==['in-transit']
        assert len([e for e in economics.calculate(db)[0] if e['cost']])==1


def test_profit_breakdown_explains_sold_order_and_two_refusals():
    def entry(status,profit,fees,revenue=0):
        return {'order_id':status,'external':'store/number/sku/0','status':status,
          'ordered_units':1,'bought_units':int(status=='BOUGHT'),'ordered':574400,'revenue':revenue,
          'cost':215783 if status=='BOUGHT' else 0,'fees':fees,'tax':34464 if status=='BOUGHT' else 0,
          'expenses':0,'promotion':0,'profit':profit,'preliminary':True}
    summary=economics.totals([entry('BOUGHT',17558,306595,574400),
        entry('CANCELLED',-21892,21892),entry('RETURNED',-23842,23842)])
    assert summary['profit']==-28176
    assert summary['bought_profit']==17558
    assert summary['exception_profit']==-45734
    assert summary['bought_fees']==306595
    assert summary['exception_fees']==45734
    assert summary['exception_units']==2 and len(summary['orders'])==3
    assert summary['profit']==summary['bought_profit']+summary['exception_profit']+summary['other_profit']

@pytest.mark.parametrize('source',['ozon','yandex'])
def test_positive_accrual_before_buyout_is_not_profit(setup,monkeypatch,source):
    from api.db.models import Order
    from api.services.common import rows
    if source=='ozon':
        _,_,_,sessions=prepare_ozon(setup,monkeypatch);name='store';now=stamp()
    else:
        _,_,sessions,now=prepare(setup,monkeypatch);name='yandex/10'
    with sessions.begin() as db:
        config=ledger.record(db,name,'control','start').data
        user=rows(db,User)[0]
        ledger.apply_post(db,user,name,config,post('legacy',now))
        p={**post('number',now+timedelta(seconds=1)),'status':'delivering'}
        ledger.apply_post(db,user,name,config,p)
        order,=rows(db,Order)
        ledger.save(db,name,'control','net',{str(order.id):279000})
        db.flush()
        result=economics.calculate(db)[0][0]
        assert result['bought_units']==0 and result['revenue']==0
        assert result['profit']==0 and result['pending_accrual']==279000
        assert result['financial_state']=='awaiting_buyout'
        assert result['order_number']=='number'
        summary=economics.totals([result])
        assert summary['other_profit']==0 and summary['pending_accrual']==279000
        # Completed buyout uses the same accrual once; tax is shown separately.
        ledger.apply_post(db,user,name,config,{**p,'status':'delivered'})
        db.flush()
        result=economics.calculate(db)[0][0]
        assert result['pending_accrual']==0 and result['bought_units']==1
        assert result['financial_state']=='ready'
        assert result['profit']==279000-result['cost']
        assert result['tax']==0 and result['tax_missing']
        # Refusal costs still reduce the product result.
        order.internal_status='CANCELLED';ledger.save(db,name,'control','net',{str(order.id):-21892})
        db.flush()
        result=economics.calculate(db)[0][0]
        assert result['profit']==-21892 and result['pending_accrual']==0

def test_yandex_scheduled_payment_and_reference_points_are_not_profit(setup,monkeypatch):
    from test_yandex_accounting import transaction
    from api.services import yandex_sync
    _,_,sessions,now=prepare(setup,monkeypatch)
    with sessions.begin() as db:
        config=ledger.record(db,'yandex/10','control','start').data
        user=rows(db,User)[0]
        ledger.apply_post(db,user,'yandex/10',config,post('old',now))
        p={**post('processing',now+timedelta(seconds=1)),'status':'awaiting_packaging'}
        ledger.apply_post(db,user,'yandex/10',config,p)
        for ref,amount,label,status in [('buyer','1372','Платёж покупателя','Будет переведён по графику выплат'),
              ('points','1418','Баллы за скидку Маркета','Справочно: будет пополнен баланс')]:
            raw={**transaction(ref,'processing',amount),'transactionSource':label,'paymentStatus':status}
            ledger.save(db,'yandex/10','transaction',ref,raw)
        db.flush();excluded,pending=yandex_sync.reconcile(db,'yandex/10',config);db.flush()
        assert not excluded and not pending
        entry,=economics.calculate(db)[0]
        assert entry['financial_state']=='awaiting_buyout'
        assert entry['pending_accrual']==279000 and entry['profit']==entry['revenue']==0
        from api.db.models import Cash
        assert not [c for c in rows(db,Cash) if c.order_id==entry['order_id']]

def test_failed_report_restarts_same_window_without_erasing_history(setup, monkeypatch):
    _,_,sessions,now = prepare(setup,monkeypatch)
    client = "yandex/10"
    monkeypatch.setattr(sync,"gather",lambda *a:([],[],[]))
    monkeypatch.setattr(sync.reports,"request",lambda *a:{"result":{"status":"FAILED"}})
    monkeypatch.setattr(sync.reports,"generate",lambda *a:"new")
    with sessions.begin() as db:
        ledger.save(db,client,"control","report",{"id":"failed"})
        ledger.save(db,client,"settlements","previous",{"items":[]})
    sync.tick(client)
    with sessions() as db:
        assert not ledger.record(db,client,"control","report")
        assert ledger.record(db,client,"control","progress").data["finance_error"]
        assert ledger.record(db,client,"settlements","previous")
    sync.tick(client)
    with sessions() as db:
        assert ledger.record(db,client,"control","report").data["id"]=="new"


def test_yandex_quota_is_shared(monkeypatch):
    reports=sync.reports
    monkeypatch.setattr(reports,"_next_generation",0)
    monkeypatch.setattr(reports,"request",lambda *a:{"result":{"reportId":"ok"}})
    assert reports.generate_points(1,"2026-11")=="ok"
    with pytest.raises(HTTPException) as exc:
        reports.generate({"business":1,"campaign":2},"2026-11-01","2026-11-02")
    assert exc.value.status_code==429


def test_pending_cost_and_short_order_number(setup,monkeypatch):
    _,_,_,sessions=prepare_ozon(setup,monkeypatch)
    now=stamp()
    new={**post("1-2-1",now+timedelta(seconds=1)),"order_number":"1-2"}
    events=[(now,0,"old",post("old",now)),(stamp(new["date"]),0,new["number"],new)]
    charges=[dict(number="1-2",kind="ITEM",minor=-300,skus=[],currency="RUB"),
             dict(number="1-2-1",kind="POSTING",minor=-900,skus=["bag"],currency="RUB")]
    monkeypatch.setattr(ozon_sync,"gather",lambda *a:(events,charges))
    ozon_sync.sync()
    with sessions() as db:
        x,=economics.calculate(db)[0]
        assert x["accrual_pending"] and x["cost"]>0 and x["revenue"]==0
        assert x["fees"]==1200 and x["profit"]==-1200-x["cost"]
        assert economics.totals([x])["pending_units"]==1
    charges.append({**charges[1],"minor":80000})
    ozon_sync.sync()
    with sessions() as db:
        x,=economics.calculate(db)[0]
        assert not x["accrual_pending"] and x["profit"]==78800-x["cost"]
        assert x["cost"]>0

def test_missing_market_orders_batched(monkeypatch):
    calls=[]
    def postings(campaign,body):
        if "orders" in body:
            calls.append(body["orders"])
        return []
    monkeypatch.setattr(sync.feed,"postings",postings)
    monkeypatch.setattr(sync.feed,"returns",lambda *a:[])
    sync.gather({"campaign":10},"2026-12-01","2026-12-02",{"1"},set(map(str,range(1,104))))
    assert list(map(len,calls))==[50,50,2]
    assert sum(calls,[])==list(range(2,104))


def test_ozon_cancel_before_dispatch_never_moves_goods(setup,monkeypatch):
    from api.db.models import Movement, Order
    from api.services import old_stock
    _,_,_,sessions=prepare_ozon(setup,monkeypatch)
    with sessions.begin() as db:
        old_stock.adjust(db,1,-1)
        cfg=ledger.record(db,"store","control","start").data
        event={**post("cancel",stamp()+timedelta(seconds=1)),"status":"cancelled","after_ship":False}
        ledger.apply_post(db,rows(db,User)[0],"store",cfg,event)
        db.flush()
        order,=rows(db,Order)
        assert order.internal_status=="CANCELLED"
        assert not rows(db,Movement,order_id=order.id)

def test_item_breakdown_requires_exact_total_and_preserves_choice(setup,monkeypatch):
    from api.adapters import ozon_feed
    _,_,_,sessions=setup
    def part(sku,value):
        return {"sku":sku,"fees":[{"accrued":{"amount":value,"currency":"RUB"}}]}
    raw={"unit_number":"p","accrued_category":"ITEM","total_amount":{"amount":"-5.90","currency":"RUB"},
         "item_fees":{"fees":[part(1,"-1.98"),part(2,"-3.92")]}}
    monkeypatch.setattr(ozon_feed,"pages",lambda *a:[raw])
    fee,=ozon_feed.daily("2026-12-01")
    with sessions.begin() as db:
        ledger.save(db,"store","posting","p",{"lines":{"1":{"qty":1,"ids":[1]},"2":{"qty":1,"ids":[2]}}})
        db.flush()
        assert ledger.distribute(db,"store",[fee])==({1:-198,2:-392},0,[])
        raw["total_amount"]["amount"]="-5.91"
        assert "item_breakdown" not in ozon_feed.daily("2026-12-01")[0]
        original={k:v for k,v in fee.items() if k!="item_breakdown"}
        _,_,review=ledger.distribute(db,"store",[original])
        ledger.save(db,"store","fee_choice",review[0]["ref"],{"outside":True})
        db.flush()
        assert ledger.distribute(db,"store",[fee])==({},-590,[])
