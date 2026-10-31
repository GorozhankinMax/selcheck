import httpx
import pytest
from fastapi import HTTPException
from api.adapters import ozon
from test_api import setup


def test_preview_auth(setup, monkeypatch):
    client, admin, user, _ = setup
    monkeypatch.setattr(ozon, "catalog_preview", lambda: {"connected":True,"items":[]})
    assert client.get("/api/integrations/ozon/preview").status_code == 401
    assert client.get("/api/integrations/ozon/preview",headers=user).status_code == 403
    assert client.get("/api/integrations/ozon/preview",headers=admin).json()["connected"]


def test_catalog_filters_sensitive_fields(monkeypatch):
    monkeypatch.setenv("OZON_CLIENT_ID","123")
    monkeypatch.setenv("OZON_API_KEY","secret")
    def post(self,url,headers,json):
        assert url.endswith("/v3/product/list")
        assert headers["Api-Key"] == "secret"
        return httpx.Response(200,json={"result":{"items":[{"product_id":1,"offer_id":"bag","extra":"private"}],"total_items":1}})
    monkeypatch.setattr(httpx.Client,"post",post)
    assert ozon.catalog_preview()["items"] == [{"product_id":1,"offer_id":"bag"}]


def test_missing_key(monkeypatch):
    monkeypatch.delenv("OZON_API_KEY",raising=False)
    with pytest.raises(HTTPException) as e:
        ozon.catalog_preview()
    assert e.value.status_code == 503
