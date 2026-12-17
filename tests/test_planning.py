from collections import Counter
from datetime import date
from decimal import Decimal as D

from api.db.models import DemandForecast, Movement, Order, Product, Setting
from api.services.common import rows, stamp
from api.services.planning import DAY, estimate, evaluate, forecast, project, snapshot
from tests.test_accounting import db, order, purchase


def test_disjoint_weights_and_growth():
    predictions, trend, means = estimate([8]*7 + [4]*23 + [2]*60)
    assert means == [8,4,2] and trend >= 50
    assert predictions[0] == D("6.55")
    assert estimate([20,1,1,1,0,0,0]+[2]*28)[1] is None
    assert estimate([0]*7+[3]*28)[1] == -100
    assert estimate([0,2])[0][0] == 1


def test_shortage_is_not_backlog():
    assert project(2, Counter({25:150}), D(4), 36, 30, 10) == (98,54,16)
    assert project(2, Counter({25:300}), D(4), 36, 30, 10) == (98,0,54)
    assert project(0, Counter({13:100}), D(2), 10, 10, 0)[:2] == (20,6)
    assert project(0, Counter(), D(0), 10, 10, 0) == (0,0,None)


def test_stockout_preserves_demand_and_returns_reduce_usage(db):
    purchase(db, 10)
    now = stamp("2026-12-17T09:00:00Z")
    for m in rows(db,Movement):
        m.created_at = now - 12*DAY
    for status in ("BOUGHT","RETURNED"):
        o = db.get(Order, order(db,5))
        o.ordered_at = now - 10*DAY
        o.internal_status = status
    for m in rows(db,Movement,location="RESERVED"):
        m.created_at = now - 10*DAY
    x = forecast(db,db.get(Product,1),{},now)
    assert x["observed"] == 2 and x["gross"] == 5
    assert x["keep"] == 50 and x["speed"] == 2.5


def test_training_only_on_full_weeks():
    monday = date(2026,11,2)
    records = [DemandForecast(day=(monday+7*i*DAY).isoformat(),
        data=dict(expected=3, variants=[3,7,10],trained=True)) for i in range(4)]
    counts = Counter({monday+i*DAY:1 for i in range(28)})
    today = monday+21*DAY
    assert evaluate(records,set(counts),counts,today)[0] == 1
    assert evaluate(records,set(counts)-{monday},counts,today)[0] == 0


def test_daily_snapshot_and_opt_in(db, monkeypatch):
    monkeypatch.setenv("ADMIN_TELEGRAM_ID","1")
    monkeypatch.setenv("BOT_TOKEN","unused")
    purchase(db,1)
    order(db)
    now = stamp("2026-12-17T09:00:00Z")
    for m in rows(db,Movement):
        m.created_at = now-2*DAY
    rows(db,Order)[0].ordered_at = now-2*DAY
    assert not snapshot(db,now)[1]
    db.add(Setting(key="planning_alerts",value=True))
    assert snapshot(db,now)[1]
    assert not snapshot(db,now)[1]
    assert not snapshot(db,now+DAY)[1]
    assert len(rows(db,DemandForecast)) == 2
