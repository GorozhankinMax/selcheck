import httpx
import pytest
from fastapi import HTTPException
from api.adapters import yandex
from test_api import setup


def test_preview_authorization(setup, monkeypatch):
    client, admin, member, _ = setup
    monkeypatch.setattr(yandex, "preview", lambda *args: {"shops": [], "next": None})
    path = "/api/integrations/yandex/preview"
    assert client.get(path).status_code == 401
    assert client.get(path, headers=member).status_code == 403
    assert client.get(path, headers=admin).json() == {"shops": [], "next": None}
    assert client.get(path+"?business_id=-1", headers=admin).status_code == 422


def test_catalog_pagination_and_minimal_response(monkeypatch):
    def request(method, path, params):
        assert method == "POST"
        assert path == "/v2/businesses/12/offer-mappings"
        assert params == {"limit": 100, "pageToken": "next"}
        return {"result": {"offerMappings": [{"offer": {"offerId": "bag", "name": "Bag",
                "purchasePrice": "private"}, "mapping": {"marketSku": 45}}],
                "paging": {"nextPageToken": "last"}}}
    monkeypatch.setattr(yandex, "request", request)
    assert yandex.preview(12, "next") == {
        "items": [{"offer_id": "bag", "name": "Bag", "market_sku": 45}], "next": "last"}


def test_key_is_server_only_and_errors_are_safe(monkeypatch):
    monkeypatch.setenv("YANDEX_API_KEY", "test-secret")
    def handler(req):
        assert req.headers["Api-Key"] == "test-secret"
        return httpx.Response(403, json={"errors": [{"message": "test-secret"}]})
    original = httpx.Client
    monkeypatch.setattr(yandex.httpx, "Client", lambda **kw: original(transport=httpx.MockTransport(handler), **kw))
    with pytest.raises(HTTPException) as error:
        yandex.preview()
    assert error.value.status_code == 502
    assert "test-secret" not in error.value.detail
