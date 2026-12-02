"""Safe read-only visibility into imported marketplace orders, including legacy sales."""
from api.db.models import OzonRecord, YandexRecord, Product
from .common import rows


def account_names(db):
    return {r.data["account_id"]: "Яндекс · " + r.data["name"]
            for r in rows(db, YandexRecord, kind="control", ref="start")
            if r.data.get("account_id") and r.data.get("name")}


def recent_orders(db, client, limit=20):
    cls = YandexRecord if client.startswith("yandex/") else OzonRecord
    applied = {r.ref:r.data for r in rows(db, cls, client=client, kind="posting")}
    events = {r.ref:r.data for r in rows(db, cls, client=client, kind="event_post")}
    result = []
    for number in applied.keys() | events.keys():
        post = applied.get(number)
        event = events.get(number, {})
        items = []
        if post:
            for sku,line in post["lines"].items():
                product = db.get(Product, line["pid"]) if line["pid"] else None
                items.append({"name":product.name if product else sku,"quantity":line["qty"],
                              "old":line["old"] if product else None,"new":len(line["ids"]) if product else None,
                              "returned_old":line.get("returned_old",0),"released":line.get("released",False)})
        else:
            items = [{"name":i["offer_id"],"quantity":i["quantity"],"old":None,"new":None}
                     for i in event.get("items",[])]
        result.append({"number":number,"date":event.get("date") or (post or {}).get("date"),
                       "status":event.get("status") or (post or {}).get("status"),
                       "scheme":event.get("scheme") or (post or {}).get("scheme"),
                       "processed":post is not None,"items":items})
    result.sort(key=lambda r:(r["date"] or "",r["number"]),reverse=True)
    return result[:limit]
