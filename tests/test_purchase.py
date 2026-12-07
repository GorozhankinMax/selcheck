import pytest
from test_accounting import db, actor, purchase
from api.db.models import Shipment, ShipmentItem, Cash, Batch
from api.services import shipments
from api.services.common import get, rows
from api.services.purchase import quote


def payload(**changes):
    return dict(currency="CNY", number="CNY-1", supplier="Карго", cny_rate="12.5",
                cargo_percent="5", transfer_percent="3", actual_paid="47320",
                items=[dict(product_id=1, quantity=100, unit_cost="35")], **changes)


def test_quote_fee_order_and_actual_difference():
    q = quote(payload())
    assert q["goods_cny_minor"] == 350000
    assert q["cargo_cny_minor"] == 17500
    assert q["converted_minor"] == 4593750
    assert q["transfer_minor"] == 137813
    assert q["expected_minor"] == 4731563
    assert q["difference_minor"] == 437
    assert q["allocations"] == [4732000]


def test_allocation_exact_kopecks_and_zero_weight():
    p = payload()
    p.update(actual_paid="1", items=[dict(quantity=1, unit_cost=x) for x in ["1", "2", "0"]])
    assert quote(p)["allocations"] == [33, 67, 0]


@pytest.mark.parametrize("key,value", [("cny_rate", "0"), ("cny_rate", "NaN"), ("cny_rate", "1.1234567"), ("cargo_percent", "101"), ("transfer_percent", "-1"), ("actual_paid", "0")])
def test_invalid_terms(key, value):
    p = payload()
    p[key] = value
    with pytest.raises(ValueError):
        quote(p)


def test_cny_payment_controls_cash_and_batch(db):
    sid = shipments.create(db, actor(db), payload())["id"]
    db.flush()
    i = rows(db, ShipmentItem, shipment_id=sid)[0]
    assert i.purchase_minor == 4732000
    assert i.unit_cny_minor == 3500
    assert sum(c.amount_minor for c in rows(db, Cash, shipment_id=sid)) == -4732000
    shipments.receive(db, actor(db), {"id": sid, "items": [{"id": i.id, "received": 100}]})
    db.flush()
    assert rows(db, Batch, shipment_item_id=i.id)[0].total_cost_minor == 4732000


def test_legacy_conversion_preserves_history_and_blocks_stale_edit(db):
    sid = purchase(db, q=100, unit="325", receive=False)
    s = get(db, Shipment, sid)
    assert s.purchase_terms is None
    i = rows(db, ShipmentItem, shipment_id=sid)[0]
    p = payload()
    p.update(id=sid, edit_token=shipments.edit_token(db, s), date=s.ordered_at.isoformat())
    p["items"][0]["id"] = i.id
    shipments.update(db, actor(db), p)
    db.flush()
    cash = rows(db, Cash, shipment_id=sid)
    assert len(cash) == 3
    assert cash[0].amount_minor == -3250000
    assert sum(c.amount_minor for c in cash) == -4732000
    assert s.purchase_terms["actual_minor"] == i.purchase_minor == 4732000
    with pytest.raises(ValueError, match="изменилась"):
        shipments.update(db, actor(db), p)


def test_cny_requires_actual_payment(db):
    p = payload()
    p.pop("actual_paid")
    with pytest.raises(ValueError, match="фактически"):
        shipments.create(db, actor(db), p)


def test_received_cny_finance_is_locked_but_metadata_can_change(db):
    p = payload()
    sid = shipments.create(db, actor(db), p)["id"]
    db.flush()
    s = get(db, Shipment, sid)
    i = rows(db, ShipmentItem, shipment_id=sid)[0]
    shipments.receive(db, actor(db), {"id": sid, "items": [{"id": i.id, "received": 100}]})
    db.flush()
    p.update(id=sid, edit_token=shipments.edit_token(db, s), date=s.ordered_at.isoformat(), actual_paid="48000")
    p["items"][0]["id"] = i.id
    with pytest.raises(ValueError, match="до приемки"):
        shipments.update(db, actor(db), p)
    p.pop("items")
    p["supplier"] = "Уточненный поставщик"
    shipments.update(db, actor(db), p)
    assert s.purchase_terms["actual_minor"] == 4732000


def test_add_item_to_cny_shipment(db):
    from api.services import catalog
    catalog.product(db, actor(db), {"name": "Second", "sku": "SECOND", "weight_g": 100})
    sid = shipments.create(db, actor(db), payload())["id"]
    db.flush()
    s = get(db, Shipment, sid)
    i = rows(db, ShipmentItem, shipment_id=sid)[0]
    p = payload()
    p.update(id=sid, edit_token=shipments.edit_token(db, s), date=s.ordered_at.isoformat())
    p["items"][0]["id"] = i.id
    p["items"].append(dict(product_id=2, quantity=10, unit_cost="35"))
    shipments.update(db, actor(db), p)
    db.flush()
    items = rows(db, ShipmentItem, shipment_id=sid)
    assert len(items) == 2
    assert items[1].quantity == 10
    assert sum(x.purchase_minor for x in items) == 4732000


def test_product_dimensions_reallocate_delivery_without_cash(db):
    from api.services import catalog
    from api.db.models import Product
    catalog.product(db, actor(db), {"name":"Second", "sku":"S", "weight_g":360,"length_mm":310,"width_mm":30,"height_mm":160})
    p=payload()
    p["items"].append(dict(product_id=2,quantity=100,unit_cost="50"))
    sid=shipments.create(db,actor(db),p)["id"]
    db.flush()
    lines=rows(db,ShipmentItem,shipment_id=sid)
    shipments.receive(db,actor(db),{"id":sid,"items":[{"id":i.id,"received":i.quantity} for i in lines]})
    shipments.costs(db,actor(db),dict(id=sid,delivery="7500",total_usd="90",insurance_usd="15",packaging_usd="5"))
    db.flush()
    cash_count=len(rows(db,Cash))
    old=lines[0].delivery_minor
    catalog.product(db,actor(db),dict(id=2,name="Second",sku="S",width_mm=80))
    db.flush()
    assert lines[1].width_mm == 80
    assert lines[0].delivery_minor != old
    assert sum(i.delivery_minor for i in lines) == 750000
    assert len(rows(db,Cash)) == cash_count
    for i in lines:
        assert rows(db,Batch,shipment_item_id=i.id)[0].total_cost_minor == i.purchase_minor+i.delivery_minor+i.direct_minor


def test_actual_payment_cny_uses_rate_without_reapplying_commissions(db):
    p=payload()
    p.update(actual_payment_currency="CNY",actual_paid_cny="123.45",cny_rate="13.16",cargo_percent="10",transfer_percent="5",actual_paid="99999")
    q=quote(p)
    assert q["actual_minor"]==162460
    assert q["actual_cny_minor"]==12345 and q["actual_currency"]=="CNY"
    sid=shipments.create(db,actor(db),p)["id"]
    db.flush()
    s=get(db,Shipment,sid)
    assert s.purchase_terms["actual_minor"]==162460
    assert sum(c.amount_minor for c in rows(db,Cash,shipment_id=sid))==-162460
    i=rows(db,ShipmentItem,shipment_id=sid)[0]
    p.update(id=sid,edit_token=shipments.edit_token(db,s),date=s.ordered_at.isoformat(),cny_rate="14",items=[{**p["items"][0],"id":i.id}])
    shipments.update(db,actor(db),p);db.flush()
    assert sum(c.amount_minor for c in rows(db,Cash,shipment_id=sid))==-172830
    assert s.purchase_terms["actual_currency"]=="CNY" and s.purchase_terms["actual_cny_minor"]==12345
    assert s.purchase_terms["actual_minor"]==172830
    for value in ["0","-1","0.001"]:
        with pytest.raises(ValueError):quote({**p,"actual_paid_cny":value})
    with pytest.raises(ValueError):quote({**p,"actual_payment_currency":"USD"})
