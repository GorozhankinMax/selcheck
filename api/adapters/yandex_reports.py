"""Asynchronous financial reports; payments are the sole monetary source."""
import io
import json
import zipfile
from pathlib import PurePosixPath
from urllib.parse import urlparse
import httpx
from api.adapters.yandex import request
from api.adapters.yandex_feed import signed
from api.services.common import fail


def generate(config, start, end):
    return request("POST", "/v2/reports/united-netting/generate", {"format":"JSON", "language":"RU"},
                   {"businessId":config["business"], "campaignIds":[config["campaign"]],
                    "dateFrom":start, "dateTo":end})["result"]["reportId"]


def parse_archive(content):
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        files = [f for f in archive.infolist() if PurePosixPath(f.filename).name == "transaction_date.json"]
        if len(files) != 1 or files[0].file_size > 30_000_000:
            fail("Не распознан лист transaction_date отчета Яндекса")
        data = json.loads(archive.read(files[0]), parse_float=str)
    if isinstance(data, dict):
        data = data.get("rows", data.get("data"))
    if not isinstance(data, list) or not all(isinstance(r, dict) for r in data):
        fail("Неизвестная структура JSON отчета Яндекса")
    # Deliberately retain only accounting fields; not INN, contract or bank details.
    fields = ("transactionId", "transactionDate", "partnerId", "orderId", "shopSku", "count",
              "transactionSum", "transactionType", "transactionSource", "paymentStatus", "offerOrServiceName")
    return [{k:r.get(k) for k in fields} for r in data]


def collect(report_id):
    result = request("GET", f"/v2/reports/info/{report_id}")["result"]
    if result.get("subStatus") == "NO_DATA":
        return []
    if result["status"] in ("PENDING", "PROCESSING"):
        return None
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
    return parse_archive(content)


def charge(row):
    direction = {"начисление":1, "удержание":-1, "возврат":-1}.get(str(row.get("transactionType", "")).strip().lower())
    amount = signed(row["transactionSum"])
    if direction is None:
        fail("Неизвестный тип транзакции Яндекса: " + str(row.get("transactionType")))
    # Do not erase a correction's sign. Its semantics need a real report example.
    if amount < 0:
        fail("Отрицательная корректировка требует сверки знака с отчетом")
    return {"number":str(row.get("orderId") or ""),
            "skus":[str(row["shopSku"])] if row.get("shopSku") else [], "currency":"RUB",
            "minor":abs(amount)*direction, "kind":row["transactionType"],
            "label":row.get("transactionSource") or row.get("offerOrServiceName"),
            "transaction_id":str(row["transactionId"]), "date":row["transactionDate"]}
