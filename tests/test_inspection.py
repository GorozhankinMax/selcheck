import hashlib
from sqlalchemy import select, func
from tests.test_api import setup, cmd, create
from api.db.models import Audit, Setting, Order, OzonRecord


KEY = "inspection-test-" + "x" * 48
URL = "/api/inspection/snapshot?start=2026-01-01T00:00:00Z&end=2027-01-01T00:00:00Z"


def enabled(monkeypatch):
    monkeypatch.setenv("SELCHECK_INSPECTION_KEY_HASH", hashlib.sha256(KEY.encode()).hexdigest())
    return {"X-SelCheck-Inspection-Key": KEY}


def test_inspection_disabled_and_independent_auth(setup, monkeypatch):
    client, admin, _, _ = setup
    monkeypatch.delenv("SELCHECK_INSPECTION_KEY_HASH", raising=False)
    assert client.get(URL, headers={"X-SelCheck-Inspection-Key": KEY}).status_code == 503
    headers = enabled(monkeypatch)
    assert client.get(URL).status_code == 401
    assert client.get(URL, headers=admin).status_code == 401
    assert client.get(URL, headers={"X-SelCheck-Inspection-Key": "wrong"}).status_code == 401
    assert client.get(URL, headers=headers).status_code == 200
    monkeypatch.setenv("SELCHECK_INSPECTION_KEY_HASH", "0" * 64)
    assert client.get(URL, headers=headers).status_code == 401
    monkeypatch.setenv("SELCHECK_INSPECTION_KEY_HASH", "bad-config")
    assert client.get(URL, headers=headers).status_code == 503


def test_snapshot_matches_app_and_cannot_write(setup, monkeypatch):
    client, admin, _, sessions = setup
    order_id = create(client, admin)
    assert cmd(client, admin, "order.ship", {"ids": [order_id]}).status_code == 200
    assert cmd(client, admin, "order.buy", {"id": order_id, "actual": "1150"}).status_code == 200
    headers = enabled(monkeypatch)
    with sessions() as db:
        before = {model.__tablename__: db.scalar(select(func.count()).select_from(model)) for model in (Audit, Order)}
    response = client.get(URL, headers=headers)
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    snapshot = response.json()
    state = client.get("/api/state?start=2026-01-01&end=2027-01-01", headers=admin).json()
    assert snapshot["computed"]["report"] == state["report"]
    entry = snapshot["computed"]["entries"][0]
    assert entry["cost"] == 10000
    assert entry["allocations"][0]["quantity"] == 1
    assert snapshot["computed"]["stock"]["1"]["available"] == 99
    assert snapshot["facts"]["orders"][0]["id"] == order_id
    assert snapshot["completeness"]["truncated"] is False
    assert "commands" not in snapshot["facts"]
    assert cmd(client, headers, "order.cancel", {"id": order_id}).status_code == 401
    assert client.get("/api/state", headers=headers).status_code == 401
    assert client.post(URL, headers=headers).status_code == 405
    with sessions() as db:
        after = {model.__tablename__: db.scalar(select(func.count()).select_from(model)) for model in (Audit, Order)}
    assert before == after


def test_snapshot_redacts_nested_secrets_and_validates_dates(setup, monkeypatch):
    client, _, _, sessions = setup
    headers = enabled(monkeypatch)
    with sessions.begin() as db:
        db.add(Setting(key="test_api_key", value="hidden-setting"))
        db.add(OzonRecord(client="test", kind="control", ref="test", data={
            "apiKey": "hidden-key", "buyer": {"name": "hidden-contact"},
            "nested": [{"key": "bot_token", "value": "hidden-token"}],
            "url": "https://example.com/report?secret=hidden-url",
            "fee_minor": 1200,
        }))
    response = client.get(URL, headers=headers)
    assert response.status_code == 200, response.text
    for secret in ("hidden-setting", "hidden-key", "hidden-contact", "hidden-token", "hidden-url", "telegram_id"):
        assert secret not in response.text
    assert response.json()["facts"]["ozon_records"][0]["data"]["fee_minor"] == 1200
    for period in ("start=bad&end=bad", "start=2026-01-01&end=2025-01-01", "start=2020-01-01&end=2026-01-01"):
        assert client.get("/api/inspection/snapshot?" + period, headers=headers).status_code == 422


def test_local_client_full_cycle(setup, monkeypatch, tmp_path, capsys):
    import json
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from scripts import inspect_app

    client, _, _, _ = setup
    monkeypatch.setattr(inspect_app, "PRIVATE", tmp_path / ".env.inspection-local")
    monkeypatch.setattr(inspect_app, "PUBLIC", tmp_path / "setup.txt")
    monkeypatch.setattr("sys.argv", ["inspect_app.py", "init"])
    inspect_app.main()
    original = inspect_app.PRIVATE.read_text()
    inspect_app.main()
    assert inspect_app.PRIVATE.read_text() == original
    config = json.loads(original)
    monkeypatch.setenv("SELCHECK_INSPECTION_KEY_HASH", hashlib.sha256(config["key"].encode()).hexdigest())
    assert config["key"] not in capsys.readouterr().out

    class Bridge(BaseHTTPRequestHandler):
        def do_GET(self):
            result = client.get(self.path, headers={"X-SelCheck-Inspection-Key": self.headers.get("X-SelCheck-Inspection-Key", "")})
            self.send_response(result.status_code)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(result.content)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Bridge)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        config["base_url"] = f"http://127.0.0.1:{server.server_port}"
        inspect_app.PRIVATE.write_text(json.dumps(config))
        output = tmp_path / "snapshot.json"
        monkeypatch.setattr("sys.argv", ["inspect_app.py", "snapshot", "--start", "2026-01-01", "--end", "2027-01-01", "--output", str(output)])
        inspect_app.main()
        data = json.loads(output.read_text(encoding="utf-8"))
        assert data["computed"]["stock"]["1"]["available"] == 100
        assert data["completeness"]["counts"]["products"] == 1
        assert config["key"] not in output.read_text(encoding="utf-8")
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
