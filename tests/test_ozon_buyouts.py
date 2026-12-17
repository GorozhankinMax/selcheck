from datetime import date, timedelta

import pytest
from fastapi import HTTPException

from api.services import ozon_sync as sync, economics, tax_estimate
from api.services.common import stamp
from api.services.ozon_accounting import record
from test_api import setup
from test_accounting_regressions import prepare_ozon
from test_yandex_accounting import post


def test_buyout_report_contract(monkeypatch):
    row = dict(posting_number="1-2-1", sku=555, buyout_price=1043.55, quantity=2, amount=2087.10)
    def request(path, body):
        assert path == "/v1/finance/products/buyout"
        assert body == {"date_from":"2026-12-01", "date_to":"2026-12-15"}
        return {"products":[row]}
    monkeypatch.setattr(sync.feed, "diagnostic_request", request)
    dates = date(2026,12,1), date(2026,12,15)
    assert sync.feed.buyouts(*dates) == [dict(number="1-2-1", sku="555", qty=2, minor=208710)]
    row["amount"] = 1043.55
    with pytest.raises(ValueError):
        sync.feed.buyouts(*dates)


def test_month_rotation_and_throttle(monkeypatch):
    now = stamp("2027-01-03T15:00:00Z")
    first = date(2026,12,12)
    calls = []
    def request(start, end):
        calls.append((str(start), str(end)))
        if len(calls) == 2:
            raise HTTPException(429, headers={"Retry-After":"900"})
        return []
    monkeypatch.setattr(sync.feed, "buyouts", request)
    state = {}
    for minute in [0,5,10,20]:
        state, report = sync.refresh_buyouts(first, now.date(), now+timedelta(minutes=minute), state)
        assert bool(report) == (minute in (0,20))
        if minute == 10:
            assert sync.refresh_buyouts(date(2026,11,1), now.date(), now+timedelta(minutes=minute), state) == (state, None)
    assert calls == [("2027-01-01","2027-01-03"), ("2026-12-12","2026-12-31"),
                     ("2026-12-12","2026-12-31")]


def test_buyout_reconciles_with_delivery_and_late_sale(setup, monkeypatch):
    _,_,_,sessions = prepare_ozon(setup, monkeypatch)
    now = stamp()
    p = post("1-2-1", now+timedelta(seconds=1))
    p["items"][0]["price"] = "2319"
    events = [(now,0,"old",post("old",now)), (stamp(p["date"]),0,p["number"],p)]
    charges = [dict(number=p["number"], kind="POSTING", minor=-12900, skus=["bag"], currency="RUB")]
    monkeypatch.setattr(sync,"gather",lambda *a:(events,charges))
    items = [dict(number=n, sku="bag", qty=1, minor=104355) for n in ("old", p["number"])]
    monkeypatch.setattr(sync.feed, "buyouts", lambda *a:items)

    def check(expected, base):
        sync.sync()
        with sessions.begin() as db:
            x, = economics.calculate(db)[0]
            assert x["profit"] == expected - x["cost"]
            assert x["revenue"] == (231900 if base else 0)
            total = economics.report(db, now-timedelta(days=1), now+timedelta(days=1))["total"]
            assert total["proceeds"] == total["proceeds_by_marketplace"]["ozon"] == expected
            assert list(tax_estimate.bases(db).values()) == ([base] if base else [])
            progress = record(db,"store","control","progress")
            progress.data = {**progress.data, "buyouts":{}}

    check(91455,104355)
    check(91455,104355)
    def unavailable(*a):
        raise HTTPException(429)
    monkeypatch.setattr(sync.feed, "buyouts", unavailable)
    check(91455,104355)
    monkeypatch.setattr(sync.feed, "buyouts", lambda *a:[])
    check(-12900,None)
    monkeypatch.setattr(sync.feed, "buyouts", lambda *a:items + items)
    check(-12900,None)
    monkeypatch.setattr(sync.feed, "buyouts", lambda *a:items)
    charges.append({**charges[0],"minor":105000,"tax_components":[{"sku":"bag","cash_minor":106000}]})
    check(92100,106000)
