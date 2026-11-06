"""Read-only Yandex Market connection and catalog preview."""
import os
import httpx
from fastapi import HTTPException


def request(method, path, params=None, body=None):
    key = os.getenv("YANDEX_API_KEY", "").strip()
    if not key:
        raise HTTPException(503, "В Railway не заполнена YANDEX_API_KEY")
    try:
        with httpx.Client(timeout=20) as client:
            response = client.request(method, "https://api.partner.market.yandex.ru" + path,
                                      headers={"Api-Key": key}, params=params,
                                      json=(body or {}) if method == "POST" else None)
        if response.status_code in (401, 403):
            raise HTTPException(502, "Яндекс Маркет отклонил доступ. Проверьте токен и право просмотра данных")
        if response.status_code in (420, 429):
            raise HTTPException(429, "Яндекс Маркет ограничил запросы. Повторите позже")
        if response.status_code != 200:
            raise HTTPException(502, "Яндекс Маркет вернул HTTP " + str(response.status_code))
        data = response.json()
        if not isinstance(data, dict) or data.get("status") == "ERROR":
            raise ValueError()
        return data
    except (httpx.HTTPError, ValueError):
        raise HTTPException(502, "Не удалось получить ответ Яндекс Маркета")


def preview(business_id=None, page_token=""):
    params = {"limit": 100}
    if page_token:
        params["pageToken"] = page_token
    try:
        if business_id:
            result = request("POST", f"/v2/businesses/{business_id}/offer-mappings", params)["result"]
            items = [{"offer_id": r["offer"]["offerId"], "name": r["offer"].get("name"),
                      "market_sku": r.get("mapping", {}).get("marketSku")}
                     for r in result["offerMappings"]]
            return {"items": items, "next": result.get("paging", {}).get("nextPageToken")}
        result = request("GET", "/v2/campaigns", params)
        shops = [{"id": s["id"], "name": s.get("domain") or str(s["id"]),
                  "business_id": s["business"]["id"], "business_name": s["business"].get("name"),
                  "model": s.get("placementType"), "availability": s.get("apiAvailability")}
                 for s in result["campaigns"]]
        return {"shops": shops, "next": result.get("paging", {}).get("nextPageToken")}
    except (KeyError, TypeError, AttributeError):
        raise HTTPException(502, "Неожиданный формат ответа Яндекс Маркета")
