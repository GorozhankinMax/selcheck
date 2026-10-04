from typing import Protocol
from dataclasses import dataclass


@dataclass(frozen=True)
class ExternalOrder:
    account_id: int
    external_order_id: str
    date: str
    items: list[dict]
    external_status: str = "new"


class MarketplaceAdapter(Protocol):
    """Orders and finance cursors intentionally independent. Adapters do no stock math."""

    def fetch_orders(
        self, cursor: str | None
    ) -> tuple[list[ExternalOrder], str | None]: ...
    def fetch_finances(self, cursor: str | None) -> tuple[list[dict], str | None]: ...
