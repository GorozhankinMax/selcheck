"""Read-only connectivity and catalog preview. No accounting writes."""
import os
import httpx
from fastapi import HTTPException


def catalog_preview():
    client_id = os.getenv("OZON_CLIENT_ID", "").strip()
    key = os.getenv("OZON_API_KEY", "").strip()
    if not client_id or not key:
        raise HTTPException(503, "В Railway не заполнены OZON_CLIENT_ID и OZON_API_KEY")
    try:
        with httpx.Client(timeout=20) as client:
            response = client.post("https://api-seller.ozon.ru/v3/product/list",
                headers={"Client-Id": client_id, "Api-Key": key},
                json={"filter": {"visibility": "ALL"}, "last_id": "", "limit": 100})
        if response.status_code in (401,403):
            raise HTTPException(502, "Ozon отклонил доступ. Проверьте Client ID, ключ и права чтения товаров")
        if response.status_code == 429:
            raise HTTPException(503, "Лимит запросов Ozon. Повторите позже")
        if response.status_code != 200:
            raise HTTPException(502, "Ozon вернул ошибку HTTP " + str(response.status_code))
        result = response.json()["result"]
        items = result["items"]
        if not isinstance(items, list):
            raise ValueError()
        return {"connected": True, "items": [{"product_id": i["product_id"], "offer_id": i["offer_id"]} for i in items],
                "total": result.get("total_items", result.get("total")), "limited": len(items) >= 100}
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        raise HTTPException(502, "Не удалось получить каталог Ozon. Повторите проверку позже")
