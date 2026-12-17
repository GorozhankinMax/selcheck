"""Read-only business snapshot. Never export sessions, command receipts or credentials."""
import hashlib
import hmac
import os
import re
from datetime import datetime, timezone
from fastapi import HTTPException
from sqlalchemy import select, text
from api.db import models as m
from . import economics, inventory, return_inbox
from .common import serialize


TABLES = (
    m.Product, m.DemandForecast, m.Supplier, m.Shipment, m.ShipmentItem, m.Batch,
    m.Marketplace, m.Account, m.ProductMapping, m.Order, m.OrderItem,
    m.Movement, m.Allocation, m.OrderHistory, m.Return, m.Expense,
    m.ExpenseProduct, m.FinancialTransaction, m.Payout, m.PayoutOrder,
    m.Cash, m.Document, m.ShipmentDocument, m.Audit, m.Integration,
    m.OzonLink, m.YandexLink, m.OzonRecord, m.YandexRecord,
)
SENSITIVE = re.compile(
    r"token|secret|password|authorization|cookie|credential|api.?key|"
    r"telegram_id|init_data|request_hash|edit_token|download|file_url|"
    r"buyer|customer|recipient|phone|email|address", re.I
)


def authorize(key):
    expected = os.getenv("SELCHECK_INSPECTION_KEY_HASH", "").strip().lower()
    # Fail closed when disabled or configured incorrectly. Normal sessions do not work here.
    if not re.fullmatch(r"[0-9a-f]{64}", expected):
        raise HTTPException(503, "Служебный доступ не включен")
    supplied = hashlib.sha256((key or "").encode()).hexdigest()
    if not key or len(key) < 32 or not hmac.compare_digest(supplied, expected):
        raise HTTPException(401, "Неверный ключ служебного доступа")


def clean(value):
    if isinstance(value, dict):
        if isinstance(value.get("key"), str) and SENSITIVE.search(value["key"]):
            return {"key": "[redacted]", "value": "[redacted]"}
        return {
            str(k): "[redacted]" if SENSITIVE.search(str(k)) else clean(v)
            for k, v in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [clean(v) for v in value]
    if isinstance(value, str):
        # Signed report/document URLs may contain credentials in their query string.
        value = re.sub(r"(?i)Bearer\s+[A-Za-z0-9._~+/=-]+", "Bearer [redacted]", value)
        return re.sub(r"https?://[^\s\"<>]+", "[redacted-url]", value)
    return value


def snapshot(db, start, end):
    if db.bind.dialect.name == "postgresql":
        # All facts and derived totals use the same snapshot, even during worker writes.
        db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"))
    facts = {}
    for model in TABLES:
        query = select(model).order_by(*model.__table__.primary_key.columns)
        facts[model.__tablename__] = [serialize(row) for row in db.scalars(query)]
    facts["settings"] = [
        serialize(row) for row in db.scalars(select(m.Setting).order_by(m.Setting.key))
        if not SENSITIVE.search(row.key)
    ]
    facts["users"] = [
        {"id": row.id, "name": row.name, "role": row.role, "active": row.active}
        for row in db.scalars(select(m.User).order_by(m.User.id))
    ]
    calculated = economics.calculate(db)
    entries, _, _, _ = calculated
    return clean({
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "period": {"start_inclusive": start.isoformat(), "end_exclusive": end.isoformat()},
        "units": "Денежные поля *_minor и суммы экономики — копейки; Decimal — строки.",
        "completeness": {
            "facts": "all_history", "truncated": False,
            "counts": {key: len(value) for key, value in facts.items()},
            "exclusions": ["credentials", "sessions", "command_receipts", "contact_details", "document_contents", "signed_urls"],
            "source": "Сохраненные данные SelCheck; API маркетплейсов этим запросом не вызываются.",
        },
        "facts": facts,
        "computed": {
            "report": economics.report(db, start, end, calculated),
            "entries": [
                {**entry, "allocations": [serialize(a) for a in entry["allocations"]]}
                for entry in entries
            ],
            "stock": {str(p.id): inventory.display_stock(db, p.id) for p in db.scalars(select(m.Product))},
            "return_inbox": return_inbox.pending(db),
        },
    })
