from datetime import timedelta
from tests.test_api import setup, cmd
from api.db.models import Cash, Payout, PayoutOrder, Audit
from api.services.common import rows, stamp


def test_manual_marketplace_receipt_is_cash_only_and_retry_safe(setup):
    client, admin, nurik, sessions = setup
    date = (stamp()-timedelta(hours=1)).isoformat()
    payload = {"marketplace":"ozon","amount":"1269.75","date":date,"reference":"№ 619451","comment":"Прочая выплата"}
    before = client.get("/api/state?period=all",headers=admin).json()["report"]
    key = "manual-marketplace-receipt-1"
    first = cmd(client,nurik,"finance.marketplace_receipt",payload,key)
    assert first.status_code == 200, first.text
    assert cmd(client,nurik,"finance.marketplace_receipt",payload,key).json() == first.json()
    duplicate = cmd(client,admin,"finance.marketplace_receipt",{**payload,"reference":"619451"})
    assert duplicate.status_code == 422, duplicate.text
    state = client.get("/api/state?period=all",headers=admin).json()
    after = state["report"]
    assert after["cash_totals"]["in"] - before["cash_totals"]["in"] == 126975
    assert after["total"] == before["total"]
    with sessions() as db:
        assert len(rows(db,Payout))==1 and not rows(db,PayoutOrder)
        receipt = rows(db,Payout)[0]
        assert receipt.account_id==1 and receipt.reference=="619451"
        cash = rows(db,Cash,payout_id=receipt.id)
        assert len(cash)==1 and cash[0].amount_minor==126975
        assert stamp(cash[0].date)==stamp(date)
        assert "619451" in cash[0].label and "Прочая выплата" in cash[0].label
        assert rows(db,Audit,entity="payouts",entity_id=receipt.id)[0].actor_id==state["users"][1]["id"]
    assert cmd(client,admin,"finance.marketplace_receipt",{**payload,"marketplace":"yandex"}).status_code==200
    assert cmd(client,admin,"finance.marketplace_receipt",{**payload,"reference":""}).status_code==200


def test_manual_receipt_validation_does_not_write(setup):
    client, admin, _, sessions = setup
    payload = {"marketplace":"yandex","amount":"100","date":(stamp()-timedelta(hours=1)).isoformat()}
    for change in [{"marketplace":"avito"},{"marketplace":"other"},{"amount":"0"},{"amount":"-1"},
                   {"amount":"10.123"},{"date":""},{"date":(stamp()+timedelta(days=1)).isoformat()},
                   {"reference":"x"*121},{"comment":"x"*501}]:
        response = cmd(client,admin,"finance.marketplace_receipt",{**payload,**change})
        assert response.status_code==422,response.text
    with sessions() as db:
        assert not rows(db,Payout)
