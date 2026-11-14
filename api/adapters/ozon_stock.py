"""One-time available FBO stock snapshot; never called by periodic import."""
from fastapi import HTTPException
from .ozon import diagnostic_request


def available_fbo(offers):
    wanted = set(offers)
    found = {}
    cursor = ""
    seen = set()
    while True:
        raw = diagnostic_request("/v4/product/info/stocks", {
            "filter": {"offer_id": sorted(wanted), "visibility": "ALL"},
            "cursor": cursor, "limit": 1000,
        })
        try:
            items = raw["items"]
            total = raw["total"]
            if not isinstance(items, list) or type(total) is not int:
                raise ValueError()
            for item in items:
                offer = item["offer_id"]
                if offer not in wanted or offer in found:
                    raise ValueError()
                stocks = item["stocks"]
                if not isinstance(stocks, list):
                    raise ValueError()
                if not any(stock.get("type") == "fbo" for stock in stocks):
                    raise ValueError()
                qty = 0
                for stock in stocks:
                    if stock["type"] != "fbo":
                        continue
                    present, reserved = stock["present"], stock["reserved"]
                    if type(present) is not int or type(reserved) is not int or not 0 <= reserved <= present:
                        raise ValueError()
                    qty += present - reserved
                found[offer] = qty
            if len(found) == total:
                break
            cursor = raw["cursor"]
            if not items or not cursor or cursor in seen or len(found) > total:
                raise ValueError()
            seen.add(cursor)
        except (KeyError, TypeError, ValueError):
            raise HTTPException(502, "Не удалось получить полный остаток FBO. Учет не запущен.")
    if set(found) != wanted:
        raise HTTPException(502, "Ozon не вернул остатки всех связанных товаров. Учет не запущен.")
    return found
