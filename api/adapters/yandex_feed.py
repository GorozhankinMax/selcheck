"""Read-only Market feeds. Never store customer/contact payloads."""
from decimal import Decimal
from time import monotonic
from datetime import datetime
from zoneinfo import ZoneInfo
from api.adapters.yandex import request, preview
from api.services.common import fail, integer, money


def pages(method, path, key, params=None, body=None):
    params = {"limit": 100, **(params or {})}
    seen = set()
    deadline = monotonic() + 90
    for _ in range(100):
        if monotonic() > deadline:
            fail("Яндекс: загрузка заняла больше 90 секунд. Повторите синхронизацию")
        result = request(method, path, params, body)
        result = result.get("result", result)
        yield from result[key]
        token = result.get("paging", {}).get("nextPageToken")
        if not token:
            return
        if token in seen:
            fail("Яндекс повторил страницу; неполная загрузка не применяется")
        seen.add(token)
        params = {**params, "pageToken": token}
    fail("Яндекс: слишком большой период загрузки")


def shop(campaign):
    for row in pages("GET", "/v2/campaigns", "campaigns"):
        if row["id"] == campaign:
            if row.get("placementType") not in ("FBS", "FBY"):
                fail("Автоучет поддерживает магазины FBS и FBY")
            return {"campaign": campaign, "business": row["business"]["id"],
                    "model": row["placementType"], "name": row.get("domain") or str(campaign)}
    fail("Магазин не найден среди доступных токену")


def catalog(business):
    return {r["offer"]["offerId"] for r in pages("POST", f"/v2/businesses/{business}/offer-mappings", "offerMappings")}


def time_value(value):
    if not value:
        fail("Яндекс не передал дату заказа")
    value = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return (value if value.tzinfo else value.replace(tzinfo=ZoneInfo("Europe/Moscow"))).isoformat()


def postings(campaign, body):
    return pages("POST", f"/v2/campaigns/{campaign}/stats/orders", "orders", body=body)


def post(raw, model):
    state = raw["status"]
    states = {"PROCESSING":"awaiting_packaging", "PENDING":"awaiting_packaging",
              "RESERVED":"awaiting_packaging", "UNPAID":"awaiting_packaging",
              "DELIVERY":"delivering", "PICKUP":"delivering", "DELIVERED":"delivered",
              "RETURNED":"delivered", "PARTIALLY_RETURNED":"delivered",
              "CANCELLED_BEFORE_PROCESSING":"cancelled", "CANCELLED_IN_PROCESSING":"cancelled",
              "CANCELLED_IN_DELIVERY":"cancelled"}
    if state not in states:
        fail("Нужна сверка статуса Яндекса: " + str(state))
    items = []
    for i in raw["items"]:
        count = integer(i.get("initialCount", i["count"]), 1)
        if i["count"] not in (0, count) and state not in ("RETURNED","PARTIALLY_RETURNED"):
            fail("Частичное изменение состава заказа требует сверки")
        prices = i.get("prices") or []
        if any(p.get("type") not in ("BUYER","CASHBACK","MARKETPLACE") for p in prices):
            fail("Яндекс передал неизвестный компонент цены")
        # Gross reference only; actual proceeds come exclusively from netting.
        price = sum(Decimal(str(p["costPerItem"])) for p in prices)
        if not prices or price < 0:
            fail("Нет цены товара в ответе Яндекса")
        items.append({"sku":i["shopSku"], "offer_id":i["shopSku"], "quantity":count,
                      "price":str(price.normalize()), "currency_code":raw["currency"]})
    return {"number":str(raw["id"]), "date":time_value(raw["creationDate"]),
            "delivered_at":time_value(raw.get("statusUpdateDate") or raw["creationDate"]),
            "status":states[state], "scheme":"fbs" if model == "FBS" else "fbo", "items":items,
            "after_ship":state == "CANCELLED_IN_DELIVERY" if state.startswith("CANCELLED") else None}


def returns(campaign, start, end):
    for r in pages("GET", f"/v2/campaigns/{campaign}/returns", "returns",
                   {"fromDate": start, "toDate": end}):
        if r.get("shipmentStatus") in ("CANCELLED", "EXPIRED"):
            continue
        for item in r["items"]:
            qty = integer(item["count"], 1)
            instances = item.get("instances") or []
            destinations = []
            for inst in instances:
                if inst.get("status") in ("PICKED", "RECEIVED_ON_FULFILLMENT"):
                    destinations.append("defect" if inst.get("stockType") == "DEFECT" else
                        ("fbs" if inst["status"] == "PICKED" else "fbo") if inst.get("stockType") == "FIT" else None)
                else:
                    destinations.append(None)
            # A FBS pickup is receipt by the seller, not admission to FBY stock.
            # The seller must inspect the item before it becomes saleable.
            dest = None
            yield {"id":f"{r['id']}/{item['shopSku']}", "number":str(r["orderId"]),
                   "offer":item["shopSku"], "sku":item["shopSku"], "qty":qty,
                   "date":time_value(r.get("updateDate") or r["creationDate"]),
                   "destination":dest, "final":False, "label":r.get("shipmentStatus")}


def signed(value):
    value = Decimal(str(value)).normalize()
    return money(abs(value)) * (-1 if value < 0 else 1)
