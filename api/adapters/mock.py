"""Deterministic provider for integration tests. No API requests or inventory math."""

from dataclasses import asdict
from api.adapters.base import ExternalOrder
from api.services import orders, finance
from api.services.common import get, fail
from api.db.models import Account, Order


class MockAdapter:
    def __init__(self, order_events=None, financial_events=None):
        self.order_events = order_events or []
        self.financial_events = financial_events or []

    def fetch_orders(self, cursor=None):
        start = int(cursor or 0)
        return self.order_events[start:], str(len(self.order_events))

    def fetch_finances(self, cursor=None):
        start = int(cursor or 0)
        return self.financial_events[start:], str(len(self.financial_events))


def ingest(db, user, p):
    account = get(db, Account, p["account_id"])
    if account.marketplace not in ["ozon", "yandex"]:
        fail("Mock предназначен для Ozon / Яндекс")
    if not p.get("external_order_id"):
        fail("Нужен внешний номер заказа")
    return orders.create(db, user, p, source="mock")


def finance_event(db, user, p):
    if get(db, Order, p["id"]).sync_source != "mock":
        fail("Это не тестовый заказ")
    return finance.transaction(db, user, p, source="mock")
