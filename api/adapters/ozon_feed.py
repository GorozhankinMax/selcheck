"""Read only the fields used by the accounting importer."""
from datetime import timedelta
from decimal import Decimal
import time
from fastapi import HTTPException
from .ozon import diagnostic_request
from api.services.common import stamp, integer, money


def fetch(path, body):
    for attempt in range(4):
        try:
            return diagnostic_request(path, body)
        except HTTPException as exc:
            if exc.status_code != 429 or attempt == 3:
                raise
            delay = (exc.headers or {}).get("Retry-After", "3")
            if not delay.isdigit() or int(delay) > 60:
                raise
            time.sleep(max(int(delay), 2**attempt))


def pages(path, body, field, cursor, *, numeric=False):
    seen = set()
    while True:
        raw = fetch(path, body)
        result = raw.get("result", raw)
        items = result[field]
        if not isinstance(items, list):
            raise ValueError("Некорректный список Ozon")
        yield from items
        if not items and not result.get("has_next"):
            break
        nxt = items[-1]["id"] if numeric and items else result.get(cursor)
        if not result.get("has_next", bool(nxt) if not numeric else False):
            break
        if not nxt or nxt in seen:
            raise ValueError("Неполная страница Ozon")
        seen.add(nxt)
        body[cursor] = nxt


def posting_item(item):
    price = item.get("price")
    return {
        "offer_id": item.get("offer_id"), "sku": item.get("sku"),
        "quantity": item.get("quantity"),
        "price": price.get("amount") if isinstance(price, dict) else price,
        "currency_code": price.get("currency") if isinstance(price, dict) else item.get("currency_code"),
    }


def postings(start, end):
    while start < end:
        stop = min(start + timedelta(days=28), end)
        for scheme, version in (("fbs", 4), ("fbo", 3)):
            path = f"/v{version}/posting/{scheme}/list"
            body = {"filter": {"since": start.isoformat(), "to": stop.isoformat()},
                    "limit": 100, "cursor": ""}
            for p in pages(path, body, "postings", "cursor"):
                date = p.get("created_at") or p.get("in_process_at")
                if not date or not p["posting_number"] or not p["products"]:
                    raise ValueError("Неполное отправление Ozon")
                yield {"number": p["posting_number"], "order_number":p.get("order_number"),
                       "date": date, "scheme": scheme,
                       "delivered_at": p.get("delivered_at"),
                       "after_ship": (p.get("cancellation") or {}).get("cancelled_after_ship"),
                       "status": p["status"], "items": [posting_item(i) for i in p["products"]]}
        start = stop


def multi_unit_example(start, end, offers):
    from collections import Counter
    from .ozon import posting_finance
    checked = 0
    for post in postings(start, end):
        checked += 1
        if post["status"] != "delivered":
            continue
        counts = Counter()
        for item in post["items"]:
            if item["offer_id"] in offers and item["sku"]:
                counts[str(item["sku"])] += integer(item["quantity"], 1)
        for sku, qty in counts.items():
            if qty < 2:
                continue
            report = posting_finance(post["number"])
            matched = [r for r in report["rows"] if str(r["sku"]) == sku]
            if matched:
                return {"checked":checked, "number":post["number"], "scheme":post["scheme"],
                        "sku":sku, "date":post["date"], "qty":qty, "rows":matched}
    return {"checked":checked}


def returns_since(start, end):
    body = {"filter": {}, "last_id": 0, "limit": 100}
    for r in pages("/v1/returns/list", body, "returns", "last_id", numeric=True):
        logistic = r.get("logistic") or {}
        date = logistic.get("final_moment") or logistic.get("return_date")
        if not date or not start <= stamp(date) <= end:
            continue
        visual = (r.get("visual") or {}).get("status") or {}
        name = str(visual.get("display_name") or "").lower()
        # Arrival alone can also mean storage for handover or a defective item.
        destination = {
            "выставлен на продажу": "fbo", "возвращен в продажу": "fbo",
            "возвращён в продажу": "fbo", "возвращен в сток": "fbo",
        }.get(name) if logistic.get("final_moment") else None
        if logistic.get("final_moment") and visual.get("sys_name") == "ReturnedToOzon":
            destination = "fbo"
        product = r["product"]
        yield {"id": str(r["id"]), "number": r["posting_number"], "sku": str(product["sku"]),
               "offer": product.get("offer_id"), "qty": integer(product["quantity"], 1),
               "date": date, "destination": destination, "label": name, "final": bool(logistic.get("final_moment")),
               "scheme": str(r.get("schema", "")).lower(), "pickup_status":visual.get("sys_name")}


def item_breakdown(raw, fee):
    """Keep the original row for stable review IDs. Only trust reconciled parts."""
    parts = {}
    for product in (raw.get("item_fees") or {}).get("fees") or []:
        if not product.get("sku") or not product.get("fees"):
            return {}
        sku = str(product["sku"])
        for service in product["fees"]:
            value = service.get("accrued") or {}
            if value.get("currency") != fee["currency"] or value.get("amount") is None:
                return {}
            amount = Decimal(str(value["amount"]))
            parts[sku] = parts.get(sku, 0) + money(abs(amount).normalize()) * (-1 if amount < 0 else 1)
    return parts if sum(parts.values()) == fee["minor"] else {}


def buyouts(start, end):
    """One complete interval, no cursor. Retry on a later worker tick."""
    raw = diagnostic_request("/v1/finance/products/buyout",
                             {"date_from": str(start), "date_to": str(end)})
    if not isinstance(raw["products"], list) or raw.get("has_next"):
        raise ValueError("Неполный отчет о выкупах Ozon")
    result = []
    for item in raw["products"]:
        number = item["posting_number"]
        sku = str(integer(item["sku"], 1))
        qty = integer(item["quantity"], 1)
        amount = money(item["amount"])
        if (not isinstance(number, str) or not number.strip() or not amount
                or item.get("currency_code", "RUB") != "RUB"
                or money(item["buyout_price"]) * qty != amount):
            raise ValueError("Некорректная строка выкупа Ozon")
        result.append({"number":number, "sku":sku, "qty":qty, "minor":amount})
    return result


def daily(day):
    body = {"date": str(day), "last_id": ""}
    result = []
    for a in pages("/v1/finance/accrual/by-day", body, "accruals", "last_id"):
        total = a["total_amount"]
        value = Decimal(str(total["amount"]))
        products = (a.get("posting") or {}).get("products", [])
        skus = sorted({str(i["sku"]) for i in products if i.get("sku")})
        fee = {"number": a.get("unit_number"), "kind": a.get("accrued_category"),
                       "skus": skus, "minor": money(abs(value).normalize()) * (-1 if value < 0 else 1),
                       "currency": total["currency"], "type": a.get("accrual_id"),
                       "scheme": (a.get("posting") or {}).get("delivery_schema")}
        tax_components = []
        for product in products:
            commission = product.get("commission") or {}
            buyer, coinvestment = commission.get("sale_price"), commission.get("coinvestment")
            # Ozon accrual rows normally contain one unit. Do not guess whether
            # a multi-unit price field is a unit price or a line total.
            if (product.get("quantity") != 1 or not buyer or not coinvestment
                    or buyer.get("currency") != "RUB" or coinvestment.get("currency") != "RUB"):
                continue
            cash = Decimal(str(buyer["amount"])) + Decimal(str(coinvestment["amount"]))
            tax_components.append({"sku":str(product["sku"]),
                "cash_minor":money(abs(cash).normalize()) * (-1 if cash < 0 else 1)})
        if tax_components:
            fee["tax_components"] = tax_components
        if fee["kind"] == "ITEM" and not skus:
            breakdown = item_breakdown(a,fee)
            if breakdown:
                fee["item_breakdown"] = breakdown
        # Accept product-level breakdown only when every subtotal reconciles to
        # the authoritative signed daily amount. Never add child services twice.
        parts = []
        for product in products:
            delivery = (product.get("delivery") or {}).get("total_accrued") or {}
            if not product.get("sku") or delivery.get("currency") != fee["currency"] or product.get("commission"):
                break
            subtotal = Decimal(str(delivery["amount"]))
            parts.append({**fee, "skus":[str(product["sku"])],
                          "minor":money(abs(subtotal).normalize()) * (-1 if subtotal < 0 else 1)})
        if parts and len(parts) == len(products) and sum(p["minor"] for p in parts) == fee["minor"]:
            result.extend(parts)
        else:
            result.append(fee)
    return result
