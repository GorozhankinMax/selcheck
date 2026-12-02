import os, hashlib, hmac, json, time
from urllib.parse import urlencode
from datetime import timedelta
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import pytest
from sqlalchemy import create_engine, event, select, func
from sqlalchemy.orm import sessionmaker
from api.db.models import *
from api.services import catalog, shipments, orders, inventory, finance, economics
from api.services.common import rows, get, stamp, split
from api.bootstrap import seed
from api.auth import verify_init_data


@pytest.fixture
def db():
    engine = create_engine("sqlite://")

    @event.listens_for(engine, "connect")
    def fk(connection, _):
        connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    with sessionmaker(engine)() as db:
        seed(db)
        u = User(telegram_id=1, name="Макс", role="admin")
        db.add(u)
        db.flush()
        catalog.product(
            db,
            u,
            {
                "name": "Slim Pouch",
                "sku": "SP",
                "weight_g": 200,
                "length_mm": 100,
                "width_mm": 100,
                "height_mm": 50,
            },
        )
        yield db


def actor(db):
    return rows(db, User)[0]


def purchase(db, q=100, unit="100", receive=True):
    sid = shipments.create(
        db,
        actor(db),
        {
            "number": str(len(rows(db, Shipment)) + 1),
            "supplier": "Китай",
            "items": [{"product_id": 1, "quantity": q, "unit_cost": unit}],
        },
    )["id"]
    db.flush()
    if receive:
        shipments.receive(
            db,
            actor(db),
            {
                "id": sid,
                "items": [
                    {"id": rows(db, ShipmentItem, shipment_id=sid)[0].id, "received": q}
                ],
            },
        )
        db.flush()
    return sid


def order(db, q=1, price="1150", mp="avito"):
    acc = rows(db, Account, marketplace=mp)[0]
    id = orders.create(
        db,
        actor(db),
        {
            "account_id": acc.id,
            "items": [{"product_id": 1, "quantity": q, "price": price}],
        },
        source="manual" if mp == "avito" else "mock",
    )["id"]
    db.flush()
    return id


def bought(db, id, actual="997"):
    orders.ship(db, actor(db), {"ids": [id]})
    orders.buy(db, actor(db), {"id": id, "actual": actual})
    db.flush()


def test_01_receipt(db):
    purchase(db)
    assert inventory.stock(db, 1)["OWN_WAREHOUSE"] == 100


def test_02_reservation(db):
    purchase(db)
    order(db, mp="ozon")
    s = inventory.stock(db, 1)
    assert (s["OWN_WAREHOUSE"], s["RESERVED"], s["available"]) == (100, 1, 99)


def test_03_shipping(db):
    purchase(db)
    id = order(db, mp="ozon")
    orders.ship(db, actor(db), {"ids": [id]})
    s = inventory.stock(db, 1)
    assert (s["OWN_WAREHOUSE"], s["RESERVED"], s["CUSTOMER_DELIVERY"]) == (99, 0, 1)
    assert len(rows(db, Allocation)) == 1


def test_04_cancel(db):
    purchase(db)
    id = order(db)
    orders.cancel(db, actor(db), {"id": id})
    db.flush()
    assert inventory.stock(db, 1)["available"] == 100
    r = economics.report(db, stamp() - timedelta(days=1), stamp() + timedelta(days=1))
    assert r["total"]["ordered"] == 115000 and r["total"]["profit"] == 0


def test_05_avito_actual(db):
    purchase(db)
    id = order(db)
    bought(db, id)
    entries, *_ = economics.calculate(db)
    assert (
        entries[0]["revenue"] == 99700 and get(db, Order, id).original_minor == 115000
    )


def test_06_return_removes_revenue_retains_fee(db):
    purchase(db)
    id = order(db)
    bought(db, id)
    finance.transaction(db, actor(db), {"id": id, "kind": "logistics", "amount": "80"})
    orders.return_order(db, actor(db), {"id": id, "destination": "OWN_WAREHOUSE"})
    db.flush()
    e = economics.calculate(db)[0][0]
    assert (e["revenue"], e["bought_units"], e["cost"], e["profit"]) == (0, 0, 0, -8000)


def test_07_marketplace_return(db):
    purchase(db)
    id = order(db, mp="ozon")
    bought(db, id)
    orders.return_order(
        db, actor(db), {"id": id, "destination": "MARKETPLACE_WAREHOUSE"}
    )
    db.flush()
    s = inventory.stock(db, 1)
    assert s["available"] == 99 and s["MARKETPLACE_WAREHOUSE"] == 1


def test_08_defective_return(db):
    purchase(db)
    id = order(db)
    bought(db, id)
    orders.return_order(db, actor(db), {"id": id, "destination": "DEFECTIVE"})
    db.flush()
    s = inventory.stock(db, 1)
    assert s["DEFECTIVE"] == 1 and s["available"] == 99
    assert (
        economics.report(db, stamp() - timedelta(days=1), stamp() + timedelta(days=1))[
            "total"
        ]["losses"]
        == 10000
    )


def test_09_fifo(db):
    purchase(db, 3, "1650")
    purchase(db, 10, "1730")
    id = order(db, 5)
    orders.ship(db, actor(db), {"ids": [id]})
    a = rows(db, Allocation)
    assert [(x.batch_id, x.quantity) for x in a] == [(1, 3), (2, 2)]


def test_10_late_delivery_reprices_sold(db):
    sid = purchase(db, 10, "100")
    id = order(db)
    bought(db, id)
    assert economics.calculate(db)[0][0]["cost"] == 10000
    shipments.costs(db, actor(db), {"id": sid, "delivery": "1000"})
    db.flush()
    assert economics.calculate(db)[0][0]["cost"] == 20000
    assert inventory.stock(db, 1)["available"] == 9
    assert not rows(db, Batch)[0].preliminary


def test_11_promotion(db):
    purchase(db)
    for _ in range(20):
        id = order(db)
        bought(db, id)
    finance.expense(
        db,
        actor(db),
        {
            "amount": "5000",
            "category": "Продвижение Авито",
            "rule": "quantity",
            "product_ids": [1],
            "period_start": (stamp() - timedelta(days=1)).isoformat(),
            "period_end": (stamp() + timedelta(days=1)).isoformat(),
        },
    )
    db.flush()
    assert {x["promotion"] for x in economics.calculate(db)[0]} == {25000}


def test_12_retry_ship_idempotent(db):
    purchase(db)
    id = order(db)
    orders.ship(db, actor(db), {"ids": [id]})
    orders.ship(db, actor(db), {"ids": [id]})
    assert (
        inventory.stock(db, 1)["OWN_WAREHOUSE"] == 99 and len(rows(db, Allocation)) == 1
    )


def test_no_oversell(db):
    purchase(db, 1)
    order(db)
    with pytest.raises(ValueError):
        order(db)


def test_receipt_idempotent(db):
    sid = purchase(db, 5)
    shipments.receive(db, actor(db), {"id": sid, "items": []})
    assert inventory.stock(db, 1)["OWN_WAREHOUSE"] == 5


def test_cancel_in_delivery_keeps_physical(db):
    purchase(db)
    id = order(db)
    orders.ship(db, actor(db), {"ids": [id]})
    orders.cancel(db, actor(db), {"id": id})
    db.flush()
    assert inventory.stock(db, 1)["CUSTOMER_DELIVERY"] == 1
    orders.return_order(db, actor(db), {"id": id, "destination": "OWN_WAREHOUSE"})
    db.flush()
    assert inventory.stock(db, 1)["available"] == 100


def test_cash_distinct(db):
    purchase(db)
    id = order(db)
    bought(db, id)
    assert sum(x.amount_minor for x in rows(db, Cash)) == -1000000
    finance.payout(db, actor(db), {"ids": [id], "amount": "997"})
    db.flush()
    assert sum(x.amount_minor for x in rows(db, Cash)) == -900300
    with pytest.raises(ValueError):
        finance.payout(db, actor(db), {"ids": [id], "amount": "997"})


def test_expense_storno_and_tax_no_double(db):
    eid = finance.expense(db, actor(db), {"amount": "100", "category": "Каршеринг"})[
        "id"
    ]
    db.flush()
    finance.void_expense(db, actor(db), {"id": eid})
    db.flush()
    finance.expense(db, actor(db), {"amount": "100", "category": "Налог"})
    db.flush()
    r = economics.report(db, stamp() - timedelta(days=1), stamp() + timedelta(days=1))
    assert r["total"]["general_expenses"] == 0 and r["cash_totals"]["flow"] == -10000


def test_manual_payout_rejects_marketplaces_without_writes(db):
    purchase(db)
    for mp in ("ozon", "yandex"):
        oid = order(db, mp=mp)
        bought(db, oid)
        with pytest.raises(ValueError, match="Авито"):
            finance.payout(db, actor(db), {"ids":[oid],"amount":"997"})
    assert not rows(db, Payout) and not rows(db, PayoutOrder)


def test_profit_before_tax_and_tax_only_for_ozon_yandex(db):
    purchase(db)
    ids = {}
    for mp in ("avito", "ozon", "yandex"):
        ids[mp] = order(db, price="2790", mp=mp)
        bought(db, ids[mp], actual="2058")
    # Even an explicitly entered Avito tax base is ignored by the new policy.
    get(db, Order, ids["avito"]).tax_base_minor = 900000
    db.flush()
    before = economics.report(db, stamp() - timedelta(days=1), stamp() + timedelta(days=1))
    total = before["total"]
    assert total["tax_by_marketplace"] == {"ozon": 16740, "yandex": 16740}
    assert total["tax"] == 33480
    assert before["groups"]["marketplace"]["avito"]["tax"] == 0
    assert total["profit"] == total["net_profit"] == 3 * (205800 - 10000)
    assert economics.shipment_economics(db, 1)["profit"] == total["profit"]
    # Tax settings change only the reference tax, never the business profit.
    catalog.settings(db, actor(db), {"tax_bps": 1000, "tax_basis": "actual"})
    db.flush()
    after = economics.report(db, stamp() - timedelta(days=1), stamp() + timedelta(days=1))
    assert after["total"]["tax_by_marketplace"] == {"ozon": 20580, "yandex": 20580}
    assert after["total"]["net_profit"] == total["net_profit"]
    orders.return_order(db, actor(db), {"id": ids["yandex"], "destination": "OWN_WAREHOUSE"})
    db.flush()
    returned = economics.report(db, stamp() - timedelta(days=1), stamp() + timedelta(days=1))
    assert returned["total"]["tax_by_marketplace"] == {"ozon": 20580, "yandex": 0}


def test_telegram_auth_signature_and_expiry():
    token = "test-bot-token"
    data = {"auth_date": str(int(time.time())), "user": json.dumps({"id": 42})}
    key = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    data["hash"] = hmac.new(
        key,
        "\n".join(f"{k}={v}" for k, v in sorted(data.items())).encode(),
        hashlib.sha256,
    ).hexdigest()
    assert verify_init_data(urlencode(data), token)["id"] == 42
    with pytest.raises(ValueError):
        verify_init_data(urlencode(data), token, clock=time.time() + 600)
    with pytest.raises(ValueError):
        verify_init_data(urlencode(data), token + "bad")


def test_exact_delivery_split(db):
    assert sum(split(864501, [3, 7, 11])) == 864501
    assert split(1, [1, 1, 1]) == [1, 0, 0]


def test_inventory_stale_rejected(db):
    purchase(db)
    with pytest.raises(ValueError):
        inventory.inventory_count(
            db, actor(db), {"items": [{"product_id": 1, "expected": 99, "actual": 98}]}
        )


def test_negative_stock_protected(db):
    purchase(db, 1)
    order(db)
    with pytest.raises(ValueError):
        inventory.writeoff(
            db, actor(db), {"product_id": 1, "quantity": 1, "reason": "LOSS"}
        )


def test_return_fee_in_shipment_economics(db):
    sid = purchase(db)
    id = order(db, mp="ozon")
    bought(db, id)
    finance.transaction(db, actor(db), {"id": id, "kind": "logistics", "amount": "80"})
    orders.return_order(
        db, actor(db), {"id": id, "destination": "MARKETPLACE_WAREHOUSE"}
    )
    db.flush()
    assert economics.shipment_economics(db, sid)["profit"] == -8000


def test_mock_order_and_finance_independent(db):
    from api.adapters.mock import MockAdapter
    from api.adapters.base import ExternalOrder
    from api.services.synchronization import apply_orders, apply_finances

    purchase(db)
    account = rows(db, Account, marketplace="ozon")[0]
    provider = MockAdapter(
        [
            ExternalOrder(
                account_id=account.id,
                external_order_id="ozon-42",
                date=stamp().isoformat(),
                items=[{"product_id": 1, "quantity": 1, "price": "1000"}],
            )
        ]
    )
    events, cursor = provider.fetch_orders(None)
    oid = apply_orders(db, actor(db), "ozon", events, cursor)[0]["id"]
    db.flush()
    apply_orders(db, actor(db), "ozon", events, cursor)
    db.flush()
    assert len(rows(db, Order)) == 1
    provider.financial_events = [
        {"id": oid, "kind": "logistics", "amount": "55", "external_id": "F42"}
    ]
    events, cursor = provider.fetch_finances(None)
    apply_finances(db, actor(db), "ozon", events, cursor)
    db.flush()
    apply_finances(db, actor(db), "ozon", events, cursor)
    db.flush()
    assert len(rows(db, FinancialTransaction)) == 1
    assert (
        get(db, Integration, ("ozon", "orders")).cursor == "1"
        and get(db, Integration, ("ozon", "finance")).cursor == "1"
    )


def test_shortage_retains_loss(db):
    sid = purchase(db, 30, "100", receive=False)
    shipments.receive(
        db,
        actor(db),
        {"id": sid, "items": [{"id": rows(db, ShipmentItem)[0].id, "received": 29}]},
    )
    db.flush()
    assert inventory.stock(db, 1)["available"] == 29
    r = economics.report(db, stamp() - timedelta(days=1), stamp() + timedelta(days=1))
    assert r["total"]["losses"] == 10000


def test_promotion_redistributes_after_return(db):
    purchase(db)
    a = order(db)
    b = order(db)
    bought(db, a)
    bought(db, b)
    finance.expense(
        db,
        actor(db),
        {
            "amount": "500",
            "category": "Продвижение Авито",
            "rule": "quantity",
            "product_ids": [1],
            "period_start": (stamp() - timedelta(days=1)).isoformat(),
            "period_end": (stamp() + timedelta(days=1)).isoformat(),
        },
    )
    db.flush()
    orders.return_order(db, actor(db), {"id": a, "destination": "OWN_WAREHOUSE"})
    db.flush()
    entries = economics.calculate(db)[0]
    assert next(x for x in entries if x["order_id"] == a)["promotion"] == 0
    assert next(x for x in entries if x["order_id"] == b)["promotion"] == 50000


def test_expense_month_uses_business_timezone(db):
    purchase(db)
    oid = order(db)
    bought(db, oid)
    get(db, Order, oid).ordered_at = stamp('2026-04-15T12:00:00Z')
    finance.expense(db, actor(db), {'amount': '100', 'category': 'Упаковка',
        'marketplace': 'avito', 'date': '2026-03-31T21:30:00Z'})
    db.flush()
    entries, unapplied, _, _ = economics.calculate(db)
    assert entries[0]['expenses'] == 10000
    assert not unapplied


def test_refund_requires_payout_and_limits_total(db):
    purchase(db)
    oid = order(db)
    bought(db, oid)
    orders.return_order(db, actor(db), {'id': oid, 'destination': 'OWN_WAREHOUSE'})
    with pytest.raises(ValueError, match='выплата'):
        finance.refund_cash(db, actor(db), {'id': oid, 'amount': '997'})
    assert not rows(db, Cash, order_id=oid)

    paid = order(db)
    bought(db, paid)
    finance.payout(db, actor(db), {'ids': [paid], 'amount': '997'})
    orders.return_order(db, actor(db), {'id': paid, 'destination': 'OWN_WAREHOUSE'})
    finance.refund_cash(db, actor(db), {'id': paid, 'amount': '500'})
    finance.refund_cash(db, actor(db), {'id': paid, 'amount': '497'})
    with pytest.raises(ValueError):
        finance.refund_cash(db, actor(db), {'id': paid, 'amount': '0.01'})


def test_batch_cost_conserved_after_return_resale_and_late_delivery(db):
    sid = purchase(db, 3, '1')
    ids = [order(db) for _ in range(3)]
    for oid in ids:
        bought(db, oid, '2')
    shipments.costs(db, actor(db), {'id': sid, 'delivery': '0.01'})
    db.flush()
    def check():
        calculated = economics.calculate(db)
        assert sum(e['cost'] for e in calculated[0]) == 301
        assert economics.shipment_economics(db, sid, calculated)['profit'] == sum(e['profit'] for e in calculated[0])
    check()
    orders.return_order(db, actor(db), {'id': ids[0], 'destination': 'OWN_WAREHOUSE'})
    bought(db, order(db), '2')
    check()


def test_batch_budget_shared_by_sales_and_losses(db):
    sid = purchase(db, 3, '1')
    shipments.costs(db, actor(db), {'id': sid, 'delivery': '0.01'})
    bought(db, order(db, q=2), '4')
    inventory.writeoff(db, actor(db), {'product_id': 1, 'quantity': 1, 'reason': 'DEFECT'})
    db.flush()
    entries, _, losses, _ = economics.calculate(db)
    assert sum(e['cost'] for e in entries) + sum(l['amount'] for l in losses) == 301


def test_buy_preserves_omitted_tax_base_and_allows_explicit_clear(db):
    purchase(db)
    oid = order(db)
    orders.ship(db, actor(db), {'ids': [oid]})
    orders.buy(db, actor(db), {'id': oid, 'actual': '997', 'tax_base': '1100'})
    orders.buy(db, actor(db), {'id': oid, 'actual': '998'})
    assert get(db, Order, oid).tax_base_minor == 110000
    orders.buy(db, actor(db), {'id': oid, 'actual': '998', 'tax_base': ''})
    assert get(db, Order, oid).tax_base_minor is None


def test_edit_transit_shipment_preserves_ledger(db):
    sid = purchase(db, 10, '100', receive=False)
    s = get(db, Shipment, sid)
    old_cash = rows(db, Cash)[0]
    original_amount = old_cash.amount_minor
    original_date = old_cash.date
    item = rows(db, ShipmentItem, shipment_id=sid)[0]
    p = {'id': sid, 'edit_token': shipments.edit_token(db, s), 'number': 'Updated', 'supplier': 'New supplier',
         'date': '2026-01-15T12:00:00Z', 'comment': 'Correction', 'items': [{'id': item.id, 'quantity': 12, 'unit_cost': '110'}]}
    shipments.update(db, actor(db), p)
    db.flush()
    assert inventory.stock(db, 1)['CHINA_IN_TRANSIT'] == 12
    assert inventory.stock(db, 1)['OWN_WAREHOUSE'] == 0
    assert sum(x.amount_minor for x in rows(db, Cash)) == -132000
    assert old_cash.amount_minor == original_amount and old_cash.date == original_date
    assert item.purchase_minor == 132000
    with pytest.raises(ValueError, match='изменилась'):
        shipments.update(db, actor(db), p)
    p['edit_token'] = shipments.edit_token(db, s)
    count = len(rows(db, Cash))
    shipments.update(db, actor(db), p)
    assert len(rows(db, Cash)) == count
    shipments.receive(db, actor(db), {'id': sid, 'items': [{'id': item.id, 'received': 12}]})
    assert inventory.stock(db, 1)['CHINA_IN_TRANSIT'] == 0
    assert inventory.stock(db, 1)['OWN_WAREHOUSE'] == 12
    assert rows(db, Batch)[0].total_cost_minor == 132000


def test_edit_received_shipment_rejects_quantity_change(db):
    sid = purchase(db)
    s = get(db, Shipment, sid)
    item = rows(db, ShipmentItem, shipment_id=sid)[0]
    with pytest.raises(ValueError, match='до приемки'):
        shipments.update(db, actor(db), {'id': sid, 'edit_token': shipments.edit_token(db, s), 'number': s.number,
          'supplier': 'Китай', 'date': s.ordered_at.isoformat(), 'items': [{'id': item.id, 'quantity': 101, 'unit_cost': '100'}]})
    assert item.quantity == 100


def test_edit_metadata_does_not_change_cash(db):
    sid = purchase(db)
    s = get(db, Shipment, sid)
    count = len(rows(db, Cash))
    shipments.update(db, actor(db), {'id': sid, 'edit_token': shipments.edit_token(db, s), 'number': 'Correct number',
      'supplier': 'Китай', 'date': s.ordered_at.isoformat(), 'comment': 'Updated'})
    assert len(rows(db, Cash)) == count
    assert s.comment == 'Updated'
