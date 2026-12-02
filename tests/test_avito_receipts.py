from tests.test_api import setup, create, cmd
from api.db.models import Cash, Order, PayoutOrder
from api.services import finance, economics
from api.services.common import rows, stamp
from datetime import timedelta


def test_avito_buyout_receipt_corrections_and_no_duplicate(setup):
    client, admin, nurik, sessions = setup
    oid = create(client, admin)
    assert cmd(client, nurik, "order.ship", {"ids":[oid]}).status_code == 200
    for amount in ("890", "890", "950", "950"):
        response = cmd(client, nurik, "order.buy", {"id":oid,"actual":amount,"finance_final":False})
        assert response.status_code == 200, response.text
    state = client.get("/api/state?period=all",headers=admin).json()
    order = next(o for o in state["orders"] if o["id"]==oid)
    assert order["paid"] and order["finance_final"]
    assert state["pending_payout_minor"] == 0
    assert state["report"]["cash_totals"]["in"] - state["report"]["cash_totals"]["out"] == state["report"]["cash_totals"]["flow"]
    with sessions() as db:
        link = rows(db,PayoutOrder,order_id=oid)[0]
        entries = rows(db,Cash,payout_id=link.payout_id)
        assert len(entries)==3  # Original, reversal, corrected receipt.
        assert sum(c.amount_minor for c in entries)==95000
        assert stamp(entries[-1].date)==stamp(db.get(Order,oid).bought_at)
    assert cmd(client, admin,"payout.create",{"ids":[oid],"amount":"950"}).status_code==422


def test_backfill_preserves_manual_receipts_and_profit(setup, monkeypatch):
    client, admin, _, sessions = setup
    ids = [create(client, admin) for _ in range(2)]
    with monkeypatch.context() as legacy:
        legacy.setattr(finance,"receive_avito_buyout",lambda *args:None)
        for oid in ids:
            assert cmd(client,admin,"order.ship",{"ids":[oid]}).status_code==200
            assert cmd(client,admin,"order.buy",{"id":oid,"actual":"890"}).status_code==200
    assert cmd(client,admin,"payout.create",{"ids":[ids[0]],"amount":"890"}).status_code==200
    with sessions.begin() as db:
        before = economics.report(db,stamp()-timedelta(days=1),stamp()+timedelta(days=1))["total"]["profit"]
        finance.backfill_avito_receipts(db)
        db.flush()
        finance.backfill_avito_receipts(db)
        db.flush()
        assert len(rows(db,PayoutOrder))==2
        receipts = [c for c in rows(db,Cash) if c.payout_id]
        assert len(receipts)==2 and sum(c.amount_minor for c in receipts)==178000
        assert economics.report(db,stamp()-timedelta(days=1),stamp()+timedelta(days=1))["total"]["profit"]==before
