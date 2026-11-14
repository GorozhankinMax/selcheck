import pytest
from fastapi import HTTPException
from api.adapters import ozon_stock


def test_snapshot_paginates_and_excludes_reserved(monkeypatch):
    calls = []
    def fetch(path, body):
        calls.append(body["cursor"])
        offer = "a" if not body["cursor"] else "b"
        return {"items": [{"offer_id": offer, "stocks": [
            {"type": "fbo", "present": 5, "reserved": 2},
            {"type": "fbs", "present": 100, "reserved": 0}]}],
            "total": 2, "cursor": "next"}
    monkeypatch.setattr(ozon_stock, "diagnostic_request", fetch)
    assert ozon_stock.available_fbo(["a", "b"]) == {"a": 3, "b": 3}
    assert calls == ["", "next"]


@pytest.mark.parametrize("response", [
    {"items": [], "total": 0},
    {"items": [], "total": 1, "cursor": "next"},
    {"items": [{"offer_id": "a", "stocks": []}], "total": 1},
    {"items": [{"offer_id": "a", "stocks": [{"type": "fbo", "present": 1, "reserved": 2}]}], "total": 1},
])
def test_incomplete_snapshot_never_becomes_zero(monkeypatch, response):
    monkeypatch.setattr(ozon_stock, "diagnostic_request", lambda *args: response)
    with pytest.raises(HTTPException):
        ozon_stock.available_fbo(["a"])


def test_explicit_zero_is_valid(monkeypatch):
    monkeypatch.setattr(ozon_stock, "diagnostic_request", lambda *args: {
        "items": [{"offer_id": "a", "stocks": [{"type": "fbo", "present": 0, "reserved": 0}]}], "total": 1})
    assert ozon_stock.available_fbo(["a"]) == {"a": 0}


def test_start_freezes_snapshot_once_and_ignores_manual_fbo(setup, monkeypatch):
    from test_api import cmd
    from api.db.models import OzonLink
    from api.services import ozon_accounting as ledger
    from api.services.common import stamp
    client, admin, member, sessions = setup
    monkeypatch.setenv("OZON_CLIENT_ID", "store")
    monkeypatch.setenv("OZON_API_KEY", "test")
    with sessions.begin() as db:
        db.add(OzonLink(product_id=1, client_id="store", external_id=555, offer_id="bag"))
    assert cmd(client, admin, "ozon.opening.save", {"product_id":1, "as_of":stamp().isoformat(), "fbs":2, "fbo":99}).status_code == 200
    calls = []
    def snapshot(offers):
        calls.append(offers)
        return {"bag":3}
    monkeypatch.setattr(ozon_stock, "available_fbo", snapshot)
    assert cmd(client, admin, "ozon.start", {}).status_code == 200
    assert cmd(client, admin, "ozon.start", {}).status_code == 422
    assert len(calls) == 1
    with sessions() as db:
        assert ledger.record(db,"store","stock",1).data == {"fbs":2,"fbo":3}
        assert ledger.record(db,"store","control","start").data["opening"]["1"]["fbo_source"] == "ozon_api"


from test_api import setup
