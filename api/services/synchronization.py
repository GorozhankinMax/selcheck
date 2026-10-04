"""Independent provider runners. Caller owns DB transaction and serialization lock.
Fetch remote pages before opening a DB transaction in a future real adapter worker;
apply pages atomically with cursor update, retry with the same external IDs.
"""

from dataclasses import asdict
from api.db.models import Integration
from api.services import orders, finance
from api.services.common import stamp, get


def apply_orders(db, user, marketplace, events, next_cursor, source="mock"):
    state = get(db, Integration, (marketplace, "orders"))
    result = []
    for event in events:
        payload = asdict(event) if not isinstance(event, dict) else event
        result.append(orders.create(db, user, payload, source=source))
    state.cursor = next_cursor
    state.last_synced_at = stamp()
    state.status = "MOCK" if source == "mock" else "CONNECTED"
    state.error = None
    return result


def apply_finances(db, user, marketplace, events, next_cursor, source="mock"):
    state = get(db, Integration, (marketplace, "finance"))
    result = [
        finance.transaction(db, user, payload, source=source) for payload in events
    ]
    state.cursor = next_cursor
    state.last_synced_at = stamp()
    state.status = "MOCK" if source == "mock" else "CONNECTED"
    state.error = None
    return result
