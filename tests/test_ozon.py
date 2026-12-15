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


def test_links_saved_and_unique(setup, monkeypatch):
    from test_api import cmd
    client,admin,user,sessions=setup
    monkeypatch.setenv("OZON_CLIENT_ID","123")
    monkeypatch.setattr(ozon,"catalog_preview",lambda:{"items":[{"product_id":55,"offer_id":"bag"}]})
    p=dict(id=1,name="Slim Pouch",sku="SLIM",ozon_links=[55])
    assert cmd(client,admin,"product.save",p).status_code==200
    state=client.get("/api/state",headers=admin).json()
    assert state["products"][0]["ozon_links"][0]["external_id"]==55
    assert cmd(client,admin,"product.save",dict(name="Second",sku="SECOND",ozon_links=[55])).status_code==422
    p["ozon_links"]=[]
    assert cmd(client,user,"product.save",p).status_code==422
    assert cmd(client,admin,"product.save",p).status_code==200
    assert client.get("/api/state",headers=admin).json()["products"][0]["ozon_links"]==[]


def test_diagnostic_filters_and_no_guess(monkeypatch):
    monkeypatch.setattr(ozon,"diagnostic_request",lambda path,body:{"result":{"posting_number":"1-2-3","customer":{"name":"Private"},"product_exemplars":{"products":[{"sku":10,"exemplars":[{"exemplar_id":999,"mandatory_mark":"secret"}]}]}}})
    result=ozon.diagnose("fbs","1-2-3")
    assert result["exemplar_ids"]==["999"]
    assert "Private" not in str(result) and "secret" not in str(result)
    assert ozon.exemplar_ids({"products":[{"sku":999}]})==[]


def test_diagnostic_returns_pagination(monkeypatch):
    monkeypatch.setattr(ozon,"diagnostic_request",lambda path,body:{"returns":[{"id":12,"exemplars":[]}],"has_next":True})
    result=ozon.diagnose("returns")
    assert result["next_id"]==12
    assert result["exemplar_ids"]==[]


def test_diagnostic_access(setup,monkeypatch):
    client,admin,user,_=setup
    monkeypatch.setattr(ozon,"diagnose",lambda *args:{"data":{},"exemplar_ids":[]})
    path="/api/integrations/ozon/diagnostic"
    assert client.post(path,json={"kind":"returns"}).status_code==401
    assert client.post(path,json={"kind":"returns"},headers=user).status_code==403
    assert client.post(path,json={"kind":"returns"},headers=admin).status_code==200
    assert client.post(path,json={"kind":"delete"},headers=admin).status_code==422


def test_fbo_exemplar_outside_display_fields(monkeypatch):
    monkeypatch.setattr(ozon, "diagnostic_request", lambda *_: {"result": {"posting_number": "1-2-3", "details_from_ozon": [{"exemplar_id": "951", "private": "hidden"}]}})
    result = ozon.diagnose("fbo", "1-2-3")
    assert result["exemplar_ids"] == ["951"]
    assert result["data"] == {"result": {"posting_number": "1-2-3"}}


def test_finance_preview_keeps_signed_amount_and_exact_posting(monkeypatch):
    group = {"posting_number": "1-2-3", "accruals": [{"type_id": 12, "sku": 456,
             "accrued": {"amount": "-15.05", "currency": "RUB"}, "private": "secret"}]}
    def request(path, body):
        if path.endswith("/types"):
            return {"accrual_types": [{"id": 12, "name": "Логистика"}]}
        assert body == {"posting_numbers": ["1-2-3"]}
        return {"posting_accruals": [group]}
    monkeypatch.setattr(ozon, "diagnostic_request", request)
    row, = ozon.diagnose("finance", "1-2-3")["rows"]
    assert row["name"] == "Логистика" and row["accrued"]["value"] == "-15.05"
    assert "private" not in row
    group["posting_number"] = "1-2-4"
    with pytest.raises(HTTPException):
        ozon.diagnose("finance", "1-2-3")

def test_posting_report_retries_short_limit_once(monkeypatch):
    from api.adapters import ozon
    from fastapi import HTTPException
    responses = iter([HTTPException(429, headers={"Retry-After": "2"}), {"posting_accruals": []}])
    def request(path, body):
        result = next(responses)
        if isinstance(result, HTTPException):
            raise result
        return result
    waits = []
    monkeypatch.setattr(ozon, "diagnostic_request", request)
    monkeypatch.setattr(ozon.time, "sleep", waits.append)
    assert ozon.posting_finance("1-2-3")["rows"] == []
    assert waits == [2]


def test_accrual_limit_shared_by_worker_and_diagnostics(monkeypatch):
    calls = []
    def request(path, body):
        calls.append(path)
        if len(calls) == 1:
            raise HTTPException(429, headers={"Retry-After": "120"})
        return {}
    monkeypatch.setattr(ozon, "_request", request)
    monkeypatch.setattr(ozon, "_accrual_retry_at", 0)
    now = [1000]
    monkeypatch.setattr(ozon, "time", type("Clock", (), {"monotonic":lambda:now[0]}))
    with pytest.raises(HTTPException):
        ozon.diagnostic_request("/v1/finance/accrual/by-day", {})
    now[0] += 10
    with pytest.raises(HTTPException) as limited:
        ozon.diagnostic_request("/v1/finance/accrual/postings", {})
    assert limited.value.headers["Retry-After"] == "110"
    assert len(calls) == 1
    assert ozon.diagnostic_request("/v1/returns/list", {}) == {}
    now[0] += 110
    assert ozon.diagnostic_request("/v1/finance/accrual/types", {}) == {}
    assert len(calls) == 3
