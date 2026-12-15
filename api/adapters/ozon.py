"""Read-only connectivity and catalog preview. No accounting writes."""
import os
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from math import ceil
from threading import Lock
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


_accrual_lock = Lock()
_accrual_retry_at = 0.0


def diagnostic_request(path, body):
    # Seller API requires sequential accrual calls, including manual checks
    # while the background import is running. Other API families stay independent.
    global _accrual_retry_at
    if not path.startswith("/v1/finance/accrual/"):
        return _request(path, body)
    with _accrual_lock:
        remaining = ceil(_accrual_retry_at - time.monotonic())
        if remaining > 0:
            raise HTTPException(429, "Ожидаем снятия ограничения Ozon",
                                headers={"Retry-After": str(remaining)})
        try:
            return _request(path, body)
        except HTTPException as exc:
            if exc.status_code == 429:
                _accrual_retry_at = time.monotonic() + _report_delay((exc.headers or {}).get("Retry-After"))
            raise


def _request(path, body):
    client_id = os.getenv("OZON_CLIENT_ID", "").strip()
    key = os.getenv("OZON_API_KEY", "").strip()
    if not client_id or not key:
        raise HTTPException(503, "Не настроены ключи Ozon")
    try:
        with httpx.Client(timeout=20) as client:
            response = client.post("https://api-seller.ozon.ru"+path,
                headers={"Client-Id":client_id,"Api-Key":key},json=body)
        if response.status_code == 429:
            raise HTTPException(429, "Достигнут лимит запросов Ozon", headers={
                "Retry-After":response.headers.get("Retry-After","3")})
        if response.status_code != 200:
            raise HTTPException(502, "Ozon: HTTP " + str(response.status_code) + ". Проверьте номер отправления и права API")
        return response.json()
    except (httpx.HTTPError, ValueError):
        raise HTTPException(502, "Ozon недоступен или вернул некорректный ответ")


def safe_diagnostic(value):
    # Explicit allowlist: never return addresses, customer details, marks or credentials.
    allowed = {"result","returns","has_next","posting_number","order_number","order_id","status","schema",
        "id","source_id","clearing_id","return_clearing_id","exemplar_id","exemplars","product_exemplars",
        "products","product","sku","offer_id","product_id","name","quantity","price","currency_code",
        "logistic","return_date","type","return_reason_name","in_process_at","created_at"}
    if isinstance(value, dict):
        return {k:safe_diagnostic(v) for k,v in value.items() if k in allowed}
    if isinstance(value, list):
        return [safe_diagnostic(v) for v in value]
    return value


def exemplar_ids(value):
    found=set()
    if isinstance(value,dict):
        for k,v in value.items():
            if k=="exemplar_id" and v not in (None,0,"0",""):
                found.add(str(v))
            elif isinstance(v,(dict,list)):
                found.update(exemplar_ids(v))
    elif isinstance(value,list):
        for v in value:
            found.update(exemplar_ids(v))
    return sorted(found)


def diagnose(kind, number="", last_id=0):
    if kind == "finance":
        return posting_finance(number)
    if kind=="returns":
        raw=diagnostic_request("/v1/returns/list",{"filter":{},"limit":100,"last_id":last_id})
        entries=raw.get("returns")
        if not isinstance(entries,list):
            raise HTTPException(502,"Неожиданный формат списка возвратов Ozon")
        next_id=entries[-1].get("id") if entries and raw.get("has_next") else None
    else:
        if not number:
            raise HTTPException(422,"Укажите номер отправления")
        path="/v3/posting/fbs/get" if kind=="fbs" else "/v2/posting/fbo/get"
        body={"posting_number":number}
        if kind=="fbs":
            body["with"]={"product_exemplars":True}
        raw=diagnostic_request(path,body)
        if "result" not in raw:
            raise HTTPException(502,"Неожиданный формат отправления Ozon")
        next_id=None
    filtered=safe_diagnostic(raw)
    return {"kind":kind,"number":number,"data":filtered,"exemplar_ids":exemplar_ids(raw),"next_id":next_id}


def _report_delay(header):
    value = (header or "").strip()
    if value.isascii() and value.isdigit() and len(value) <= 10:
        return max(1, int(value))
    try:
        deadline = parsedate_to_datetime(value)
        return max(1, ceil((deadline - datetime.now(timezone.utc)).total_seconds()))
    except (ValueError, TypeError, OverflowError):
        return 3


def _posting_report(number):
    for attempt in range(2):
        try:
            return diagnostic_request("/v1/finance/accrual/postings", {"posting_numbers": [number]})
        except HTTPException as exc:
            if exc.status_code != 429:
                raise
            delay = _report_delay((exc.headers or {}).get("Retry-After"))
            if attempt or delay > 8:
                raise HTTPException(429, f"Ozon временно ограничил запросы отчета. Повторите через {delay} сек.",
                                    headers={"Retry-After": str(delay)}) from exc
            time.sleep(delay)


def posting_finance(number):
    import re
    if not re.fullmatch(r"[0-9]+-[0-9]+-[0-9]+", number):
        raise HTTPException(422, "Введите полный номер отправления Ozon")
    raw = _posting_report(number)
    groups = raw.get("posting_accruals") if isinstance(raw, dict) else None
    if not isinstance(groups, list):
        raise HTTPException(502, "Неожиданный формат отчета Ozon")
    rows = []
    for group in groups:
        if not isinstance(group, dict) or group.get("posting_number") != number:
            raise HTTPException(502, "Номер в отчете Ozon отличается от запрошенного")
        if not isinstance(group.get("accruals"), list):
            raise HTTPException(502, "Ozon не передал список начислений")
        for entry in group["accruals"]:
            if not isinstance(entry, dict):
                raise HTTPException(502, "Неожиданный формат строки начисления")
            row = {k: entry.get(k) for k in ("sku", "type_id", "accrual_date", "quantity")}
            for key in ("seller_price", "accrued"):
                amount = entry.get(key)
                if isinstance(amount, dict):
                    row[key] = {"value": amount.get("amount", amount.get("value")),
                                "currency_code": amount.get("currency", amount.get("currency_code"))}
            rows.append(row)
    if rows:
        try:
            types = diagnostic_request("/v1/finance/accrual/types", {})
            names = {str(t["id"]): t.get("name") for t in types["accrual_types"]}
        except (HTTPException, KeyError, TypeError):
            names = {}
        for row in rows:
            row["name"] = names.get(str(row["type_id"]))
    return {"number": number, "rows": rows}


def fbo_candidates(since, until, offer_id, cursor):
    from datetime import timedelta
    if since.tzinfo is None or until.tzinfo is None or not timedelta(0) < until-since <= timedelta(days=365):
        raise HTTPException(422, "Некорректный период поиска FBO")
    raw = diagnostic_request("/v3/posting/fbo/list", {
        "filter": {"since": since.isoformat(), "to": until.isoformat()},
        "limit": 100, "sort_dir": "asc", "cursor": cursor,
    })
    data = raw.get("result", raw)
    if not isinstance(data, dict) or not isinstance(data.get("postings"), list):
        raise HTTPException(502, "Неожиданный формат списка FBO")
    matches = [{"number": p["posting_number"], "status": p.get("status"), "date": p.get("created_at")}
               for p in data["postings"] if any(item.get("offer_id") == offer_id for item in p.get("products", []))]
    nxt = data.get("cursor") if data.get("has_next", bool(data.get("cursor"))) else None
    if nxt == cursor and nxt or data.get("has_next") and not nxt:
        raise HTTPException(502, "Ozon не передал следующий курсор FBO")
    return {"matches": matches, "cursor": nxt}
