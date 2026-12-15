"""Asynchronous financial reports; payments are the sole monetary source."""
import io
import json
import zipfile
import hashlib
import time
from threading import Lock
from fastapi import HTTPException
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import PurePosixPath
from urllib.parse import urlparse
import httpx
from api.adapters.yandex import request
from api.adapters.yandex_feed import signed
from api.services.common import fail


class FailedReport(ValueError):
    """This report ID cannot become ready."""


_generation_lock = Lock()
_next_generation = 0.0


def _generate(body):
    # One shared quota for all shops, previews and monthly statements.
    global _next_generation
    with _generation_lock:
        now = time.monotonic()
        if now < _next_generation:
            raise HTTPException(429, "Очередь отчётов Яндекса. Повторите через 2 минуты")
        _next_generation = now + 121
    return request("POST", "/v2/reports/united-netting/generate",
                   {"format":"JSON", "language":"RU"}, body)["result"]["reportId"]


def generate(config, start, end):
    return _generate({"businessId":config["business"], "campaignIds":[config["campaign"]],
                      "dateFrom":start, "dateTo":end})


def generate_points(business, month):
    year, number = map(int, month.split("-"))
    return _generate({"businessId":business,"monthOfYear":{"year":year,"month":number}})


def parse_archive(content, sheet="transaction_date"):
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        files = [f for f in archive.infolist() if PurePosixPath(f.filename).name == sheet+".json"]
        if len(files) != 1 or files[0].file_size > 30_000_000:
            fail("Не распознан лист transaction_date отчета Яндекса")
        data = json.loads(archive.read(files[0]), parse_float=str)
    if isinstance(data, dict):
        data = data.get("rows", data.get("data"))
    if not isinstance(data, list) or not all(isinstance(r, dict) for r in data):
        fail("Неизвестная структура JSON отчета Яндекса")
    # Deliberately retain only accounting fields; not INN, contract or bank details.
    fields = ("transactionId", "transactionDate", "partnerId", "orderId", "shopSku", "count",
              "transactionSum", "transactionType", "transactionSource", "paymentStatus", "offerOrServiceName",
              "actId", "actDate", "bankOrderId", "bankOrderDate", "bankSum", "bonusAccountYearMonth")
    return [{k:r.get(k) for k in fields} for r in data]


def collect(report_id, sheet="transaction_date"):
    result = request("GET", f"/v2/reports/info/{report_id}")["result"]
    if result.get("subStatus") == "NO_DATA":
        return []
    if result["status"] in ("PENDING", "PROCESSING"):
        return None
    if result["status"] == "FAILED":
        raise FailedReport("Яндекс завершил отчёт с ошибкой. Требуется новый запрос")
    if result["status"] != "DONE":
        fail("Яндекс не смог сформировать финансовый отчет")
    url = result["file"]
    parsed = urlparse(url)
    host = parsed.hostname or ""
    if parsed.scheme != "https" or parsed.username or parsed.port not in (None, 443) or not (
        host == "storage.yandexcloud.net" or host.endswith(".storage.yandexcloud.net") or
        host.endswith(".yandex.ru") or host.endswith(".yandex.net")):
        fail("Яндекс вернул неподдерживаемый адрес файла отчета")
    # API key is never sent to the download host; never follow redirects.
    with httpx.Client(timeout=30) as client, client.stream("GET", url) as response:
        response.raise_for_status()
        content = bytearray()
        for chunk in response.iter_bytes():
            content.extend(chunk)
            if len(content) > 15_000_000:
                fail("Отчет слишком большой; сократите период")
    return parse_archive(content, sheet)


def points_summary(rows):
    charges = [charge(r) for r in identify(rows)]
    general = [dict(r, service=raw.get("offerOrServiceName")) for r,raw in zip(charges,rows)
               if not raw.get("orderId")]
    return {"summary":summary(charges),"general":general,"rows":len(rows),
            "general_minor":sum(r["minor"] for r in general)}


def charge(row):
    if not row.get("transactionId"):
        fail("Нет ID транзакции: автоматический учет требует проверки уникальности строки")
    direction = {"начисление":1, "удержание":-1, "возврат":-1,
                 "списание":-1, "возврат списания":1,
                 "корректировка удержания":-1}.get(str(row.get("transactionType", "")).strip().lower())
    amount = signed(row["transactionSum"])
    if direction is None:
        fail("Неизвестный тип транзакции Яндекса: " + str(row.get("transactionType")))
    # The report amount is signed, including corrections. Type is descriptive;
    # applying its sign again would reverse deductions or positive corrections.
    return {"number":str(row.get("orderId") or ""),
            "skus":[str(row["shopSku"])] if row.get("shopSku") else [], "currency":"RUB",
            "minor":amount, "kind":row["transactionType"],
            "label":row.get("transactionSource") or row.get("offerOrServiceName"),
            "transaction_id":str(row["transactionId"]), "date":row["transactionDate"]}


def transaction_day(row):
    value = str(row.get("transactionDate") or "").strip()
    for fmt in ("%Y-%m-%d", "%d.%m.%Y"):
        try:
            return datetime.strptime(value[:10], fmt).date().isoformat()
        except ValueError:
            pass
    fail("Не распознана дата финансовой операции Яндекса")


def identify(rows):
    """Identity within a complete report, preserving identical legitimate rows.

    Synthetic IDs are NOT marketplace transaction IDs. Reimports must replace
    the entire transaction-date window, never append corrections to old rows.
    Payout status and bank fields are mutable and excluded from identity.
    """
    counts, result, seen = Counter(), [], {}
    fields = ("partnerId", "orderId", "shopSku", "count", "transactionDate",
              "transactionSum", "transactionType", "transactionSource",
              "offerOrServiceName", "actId", "actDate", "bonusAccountYearMonth")
    for original in rows:
        row = dict(original)
        if not row.get("transactionId"):
            digest = hashlib.sha256(json.dumps({k:row.get(k) for k in fields},
                sort_keys=True, ensure_ascii=False).encode()).hexdigest()
            counts[digest] += 1
            row["transactionId"] = f"row:{digest}:{counts[digest]}"
        ref = str(row["transactionId"])
        if ref in seen:
            if seen[ref] != row:
                fail("Различные операции с одним ID транзакции Яндекса")
            continue
        seen[ref] = row
        result.append(row)
    return result


def summary(charges):
    totals = defaultdict(int)
    for row in charges:
        if row.get("minor") is None:
            totals["unrecognized"] += 1
            continue
        label = (row.get("label") or "").lower()
        key = ("points" if "балл" in label or "совместных акци" in label
               else "services" if "услуг" in label else "money")
        totals[key] += row["minor"]
        if key == "points":
            movement = ("points_returned" if "возврат" in label else
                        "points_spent" if row["minor"] < 0 else "points_accrued")
            totals[movement] += row["minor"]
        totals["net"] += row["minor"]
    return dict(totals)


def settlements(rows):
    """Report payment orders, not extra income or per-order allocations.

    bankSum is repeated and can describe withheld funds, not just a transfer.
    Therefore preserve payment status and do not create cash-ledger receipts.
    """
    groups = {}
    for row in rows:
        if not row.get("bankOrderId") or not row.get("bankOrderDate"):
            continue
        key = (str(row["bankOrderDate"]), str(row["bankOrderId"]))
        group = groups.setdefault(key, {"date":key[0],"number":key[1],
            "amounts":set(),"statuses":set(),"orders":set(),"shops":set()})
        if row.get("bankSum") is not None:
            group["amounts"].add(signed(row["bankSum"]))
        group["statuses"].add(str(row.get("paymentStatus") or "Не указан"))
        if row.get("orderId"):
            group["orders"].add(str(row["orderId"]))
        if row.get("partnerId"):
            group["shops"].add(str(row["partnerId"]))
    result = []
    for group in groups.values():
        amounts = group.pop("amounts")
        result.append({**{k:sorted(v) if isinstance(v,set) else v for k,v in group.items()},
                       "minor":next(iter(amounts)) if len(amounts)==1 else None,
                       "conflict":len(amounts)!=1})
    return result
