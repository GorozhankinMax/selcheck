import os, time, json, hmac, hashlib, uuid
from urllib.parse import urlencode
from concurrent.futures import ThreadPoolExecutor
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from api.db.models import Base, User, Order, Allocation, Movement
from api.bootstrap import seed
from api.services.common import rows
from api.services import catalog, shipments, inventory


@pytest.fixture
def setup(tmp_path, monkeypatch):
    from api import main

    engine = create_engine(
        "sqlite:///" + str(tmp_path / "test.db"),
        connect_args={"check_same_thread": False, "timeout": 20},
    )

    @event.listens_for(engine, "connect")
    def fk(conn, _):
        conn.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    sessions = sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(main, "Session", sessions)
    monkeypatch.setenv("SESSION_SECRET", "x" * 40)
    monkeypatch.setenv("BOT_TOKEN", "unit-test-bot")
    monkeypatch.setenv("ENABLE_MOCK", "true")
    with sessions.begin() as db:
        seed(db)
        u = User(telegram_id=77, name="Макс", role="admin")
        v = User(telegram_id=78, name="Нурик", role="user")
        db.add_all([u, v])
        db.flush()
        catalog.product(db, u, {"name": "Slim Pouch", "sku": "SLIM", "weight_g": 200})
        sid = shipments.create(
            db,
            u,
            {
                "number": "P1",
                "supplier": "China",
                "items": [{"product_id": 1, "quantity": 100, "unit_cost": "100"}],
            },
        )["id"]
        from api.db.models import ShipmentItem

        shipments.receive(
            db,
            u,
            {
                "id": sid,
                "items": [{"id": rows(db, ShipmentItem)[0].id, "received": 100}],
            },
        )
    client = TestClient(main.app)

    def login(tid):
        body = {"auth_date": str(int(time.time())), "user": json.dumps({"id": tid})}
        key = hmac.new(b"WebAppData", b"unit-test-bot", hashlib.sha256).digest()
        body["hash"] = hmac.new(
            key,
            "\n".join(f"{k}={v}" for k, v in sorted(body.items())).encode(),
            hashlib.sha256,
        ).hexdigest()
        response = client.post(
            "/api/auth/telegram", json={"init_data": urlencode(body)}
        )
        assert response.status_code == 200
        return {"Authorization": "Bearer " + response.json()["token"]}

    yield client, login(77), login(78), sessions


def cmd(client, headers, action, payload, key=None):
    return client.post(
        "/api/commands",
        headers=headers,
        json={"action": action, "payload": payload, "key": key or str(uuid.uuid4())},
    )


def create(client, headers):
    return cmd(
        client,
        headers,
        "order.create",
        {"account_id": 3, "items": [{"product_id": 1, "quantity": 1, "price": "1150"}]},
    ).json()["id"]


def test_auth_and_state(setup):
    client, h, _, _ = setup
    assert client.get("/api/state").status_code == 401
    result = client.get("/api/state", headers=h)
    assert result.status_code == 200, result.text
    assert result.json()["products"][0]["stock"]["available"] == 100
    assert (
        client.post(
            "/api/auth/telegram", json={"init_data": "user=bad&hash=bad"}
        ).status_code
        == 401
    )


def test_idempotency_and_rollback(setup):
    client, h, _, sessions = setup
    k = str(uuid.uuid4())
    payload = {
        "account_id": 3,
        "items": [{"product_id": 1, "quantity": 1, "price": "1150"}],
    }
    a = cmd(client, h, "order.create", payload, k)
    b = cmd(client, h, "order.create", payload, k)
    assert a.json() == b.json()
    assert (
        cmd(client, h, "order.create", {**payload, "date": "2020-01-01"}, k).status_code
        == 409
    )
    assert (
        cmd(client, h, "order.ship", {"ids": [a.json()["id"], 99999]}).status_code
        == 422
    )
    with sessions() as db:
        assert (
            inventory.stock(db, 1)["OWN_WAREHOUSE"] == 100
            and len(rows(db, Allocation)) == 0
        )


def test_two_users_concurrent_shipping(setup):
    client, h1, h2, sessions = setup
    id = create(client, h1)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(
            pool.map(lambda h: cmd(client, h, "order.ship", {"ids": [id]}), [h1, h2])
        )
    assert all(r.status_code == 200 for r in results)
    with sessions() as db:
        assert (
            inventory.stock(db, 1)["OWN_WAREHOUSE"] == 99
            and len(rows(db, Allocation)) == 1
        )


def test_users_cannot_change_settings(setup):
    client, _, h, _ = setup
    r = cmd(client, h, "settings.save", {"tax_bps": 600, "tax_basis": "order"})
    assert r.status_code == 403


def test_state_uses_yandex_shop_names_without_changing_accounts(setup):
    from api.db.models import YandexRecord, Account
    client, admin, _, sessions = setup
    with sessions.begin() as db:
        db.add(YandexRecord(client="yandex/10",kind="control",ref="start",data={"account_id":2,"name":"Berzarina","business":1,"opening":{},"offers":{}}))
    result = client.get("/api/state", headers=admin)
    assert result.status_code == 200, result.text
    assert next(a for a in result.json()["accounts"] if a["id"]==2)["name"] == "Яндекс · Berzarina"
    with sessions() as db:
        assert db.get(Account, 2).name == "Яндекс"


def test_ui_lifecycle_http(setup):
    client, h, _, _ = setup
    id = create(client, h)
    for action, p in [
        ("order.ship", {"ids": [id]}),
        ("order.buy", {"id": id, "actual": "997"}),
        ("payout.create", {"ids": [id], "amount": "997"}),
        ("order.return", {"id": id, "destination": "DEFECTIVE"}),
        ("finance.refund", {"id": id, "amount": "997"}),
    ]:
        r = cmd(client, h, action, p)
        assert r.status_code == 200, (action, r.text)
    result = client.get("/api/state", headers=h)
    assert result.status_code == 200, result.text
    state = result.json()
    assert (
        state["report"]["total"]["revenue"] == 0
        and state["products"][0]["stock"]["DEFECTIVE"] == 1
    )


def test_session_validation(setup):
    client, h, _, sessions = setup
    assert client.get('/api/auth/session', headers=h).status_code == 200
    assert client.get('/api/auth/session').status_code == 401
    with sessions.begin() as db:
        user = db.query(User).filter_by(telegram_id=77).one()
        user.active = False
    assert client.get('/api/auth/session', headers=h).status_code == 401


def test_shipment_documents_upload_download_and_auth(setup, monkeypatch):
    import io
    from api import main
    from api.db.models import ShipmentDocument, Document
    objects = {}
    class Storage:
        def put_object(self, **kw): objects[kw['Key']] = kw['Body']
        def get_object(self, **kw): return {'Body': io.BytesIO(objects[kw['Key']])}
        def delete_object(self, **kw): objects.pop(kw['Key'], None)
    monkeypatch.setattr(main, 'storage', lambda: Storage())
    monkeypatch.setenv('S3_BUCKET', 'test')
    client, h, _, sessions = setup
    content = b'%PDF-1.4\nreceipt'
    assert client.post('/api/shipments/1/document', files={'file': ('receipt.pdf', content)}).status_code == 401
    assert client.post('/api/shipments/1/document', headers=h, files={'file': ('bad.html', b'<html>bad</html>')}).status_code == 422
    assert client.post('/api/shipments/1/document', headers=h, files={'file': ('big.pdf', b'%PDF-' + b'x' * (10 * 1024 * 1024))}).status_code == 413
    for filename, body in [('receipt.pdf', content), ('invoice.png', b'\x89PNG\r\n\x1a\nimage')]:
        r = client.post('/api/shipments/1/document', headers=h, files={'file': (filename, body)})
        assert r.status_code == 200, r.text
        did = r.json()['id']
        assert client.get(f'/api/shipment-documents/{did}').status_code == 401
        downloaded = client.get(f'/api/shipment-documents/{did}', headers=h)
        assert downloaded.content == body
        assert downloaded.headers['x-content-type-options'] == 'nosniff'
    state = client.get('/api/state', headers=h).json()
    assert len(state['shipments'][0]['documents']) == 2
    with sessions() as db:
        assert len(rows(db, ShipmentDocument)) == 2
        assert not rows(db, Document)


def test_expense_upload_still_works(setup, monkeypatch):
    from api import main
    class Storage:
        def put_object(self, **kw): pass
    monkeypatch.setattr(main, 'storage', lambda: Storage())
    monkeypatch.setenv('S3_BUCKET', 'test')
    client, h, _, _ = setup
    eid = cmd(client, h, 'expense.create', {'amount': '100', 'category': 'Прочее'}).json()['id']
    r = client.post(f'/api/expenses/{eid}/document', headers=h, files={'file': ('receipt.pdf', b'%PDF-1.4')})
    assert r.status_code == 200, r.text
    assert r.json()['expense_id'] == eid


def test_document_storage_not_configured(setup, monkeypatch):
    client, h, _, _ = setup
    for key in ['S3_ACCESS_KEY', 'S3_SECRET_KEY', 'S3_BUCKET']:
        monkeypatch.delenv(key, raising=False)
    r = client.post('/api/shipments/1/document', headers=h, files={'file': ('receipt.pdf', b'%PDF-1.4')})
    assert r.status_code == 503
    assert 'не настроено' in r.json()['detail']


def test_shipment_document_titles(setup, monkeypatch):
    from api import main
    class Storage:
        def put_object(self, **kw): pass
    monkeypatch.setattr(main, 'storage', lambda: Storage())
    monkeypatch.setenv('S3_BUCKET', 'test')
    client, h, _, _ = setup
    r = client.post('/api/shipments/1/document', headers=h,
        data={'title': 'Чек оплаты'}, files={'file': ('receipt.pdf', b'%PDF-1.4')})
    assert r.status_code == 200, r.text
    assert r.json()['title'] == 'Чек оплаты'
    did = r.json()['id']
    renamed = cmd(client, h, 'shipment.document.rename', {'id': did, 'title': 'Накладная'})
    assert renamed.status_code == 200
    assert renamed.json()['title'] == 'Накладная'
    assert renamed.json()['filename'] == 'receipt.pdf'
    assert cmd(client, h, 'shipment.document.rename', {'id': did, 'title': ' '}).status_code == 422
    assert cmd(client, {}, 'shipment.document.rename', {'id': did, 'title': 'Unauthorized'}).status_code == 401
    state = client.get('/api/state', headers=h).json()
    assert state['shipments'][0]['documents'][0]['title'] == 'Накладная'


def test_cny_quote_and_idempotent_purchase(setup):
    from test_purchase import payload
    client, headers, _, sessions = setup
    p = payload()
    assert client.post("/api/shipments/quote", json=p).status_code == 401
    quoted = client.post("/api/shipments/quote", json=p, headers=headers)
    assert quoted.status_code == 200
    assert quoted.json()["expected_minor"] == 4731563
    key = str(uuid.uuid4())
    first = cmd(client, headers, "shipment.create", p, key)
    assert first.status_code == 200, first.text
    assert cmd(client, headers, "shipment.create", p, key).json() == first.json()
    state = client.get("/api/state", headers=headers).json()
    shipment = next(s for s in state["shipments"] if s["id"] == first.json()["id"])
    assert shipment["purchase_terms"]["actual_minor"] == 4732000
    assert shipment["items"][0]["unit_cny_minor"] == 3500
    assert shipment["items"][0]["purchase_minor"] == 4732000
