import pytest
from test_accounting import db, actor
from api.db.models import Shipment, ShipmentItem, Cash, Movement, Audit
from api.services import catalog, shipments, inventory
from api.services.common import rows, get


def make_shipment(db, cny=False):
    catalog.product(db,actor(db),{"name":"Second","sku":"SECOND"})
    p={"number":"remove","supplier":"Supplier","items":[{"product_id":1,"quantity":10,"unit_cost":"100"},{"product_id":2,"quantity":5,"unit_cost":"200"}]}
    if cny: p.update(currency="CNY",actual_paid="20000",cny_rate="10",cargo_percent="0",transfer_percent="0")
    sid=shipments.create(db,actor(db),p)["id"]
    db.flush()
    return get(db,Shipment,sid),p


@pytest.mark.parametrize("cny",[False,True])
def test_remove_shipment_item_preserves_history_and_recalculates_transit(db,cny):
    s,p=make_shipment(db,cny)
    items=rows(db,ShipmentItem,shipment_id=s.id)
    original_cash=rows(db,Cash)[0]
    old_amount=original_cash.amount_minor
    p.update(id=s.id,edit_token=shipments.edit_token(db,s),date=s.ordered_at.isoformat(),items=[{**p["items"][0],"id":items[0].id}])
    shipments.update(db,actor(db),p);db.flush()
    assert len(rows(db,ShipmentItem,shipment_id=s.id))==1
    assert inventory.stock(db,2)["CHINA_IN_TRANSIT"]==0
    assert inventory.stock(db,1)["CHINA_IN_TRANSIT"]==10
    assert original_cash.amount_minor==old_amount
    assert sum(c.amount_minor for c in rows(db,Cash))==(-2000000 if cny else -100000)
    assert rows(db,Audit,entity="shipments",entity_id=s.id)[-1].before["items"][1]["product_id"]==2
    count=len(rows(db,Movement))
    with pytest.raises(ValueError,match="изменилась"):shipments.update(db,actor(db),p)
    assert len(rows(db,Movement))==count


def test_remove_received_and_empty_shipment_rejected(db):
    s,p=make_shipment(db)
    items=rows(db,ShipmentItem,shipment_id=s.id)
    base={"id":s.id,"number":s.number,"supplier":"Supplier","date":s.ordered_at.isoformat()}
    with pytest.raises(ValueError,match="хотя бы один"):
        shipments.update(db,actor(db),{**base,"edit_token":shipments.edit_token(db,s),"items":[]})
    shipments.receive(db,actor(db),{"id":s.id,"items":[{"id":i.id,"received":i.quantity} for i in items]});db.flush()
    with pytest.raises(ValueError,match="до приемки"):
        shipments.update(db,actor(db),{**base,"edit_token":shipments.edit_token(db,s),"items":[{"id":items[0].id,"quantity":10,"unit_cost":"100"}]})
    assert len(rows(db,ShipmentItem,shipment_id=s.id))==2
