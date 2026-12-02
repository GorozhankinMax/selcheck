from datetime import timezone
from tests.test_api import setup, create
from api.db.models import Order
from api.services.common import stamp


def test_periods_use_full_local_days_and_include_history(setup, monkeypatch):
    from api import main
    client, admin, _, sessions = setup
    now = stamp("2026-12-02T09:00:00Z")
    monkeypatch.setattr(main, "stamp", lambda value=None: stamp(value) if value is not None else now)
    ids = [create(client, admin) for _ in range(4)]
    with sessions.begin() as db:
        for oid, date in zip(ids, ["2024-01-01T10:00:00+03:00", "2026-11-02T12:00:00+03:00",
                                   "2026-11-03T00:00:00+03:00", "2026-12-02T23:59:59+03:00"]):
            db.get(Order, oid).ordered_at = stamp(date).astimezone(timezone.utc)
    for query, first, last, units in [
        ("period=today", "2026-12-02", "2026-12-03", 1),
        ("period=week", "2026-11-26", "2026-12-03", 1),
        ("period=month", "2026-11-03", "2026-12-03", 2),
        ("period=thirty", "2026-11-03", "2026-12-03", 2),
        ("period=all", "2024-01-01", "2026-12-03", 4),
        ("period=custom&start_day=2026-11-02&end_day=2026-11-03", "2026-11-02", "2026-11-04", 2),
    ]:
        response = client.get("/api/state?" + query, headers=admin)
        assert response.status_code == 200, response.text
        report = response.json()["report"]
        assert report["period"] == {"from": first + "T00:00:00+03:00", "to": last + "T00:00:00+03:00"}
        assert report["total"]["ordered_units"] == units
        if query == "period=all":
            assert report["chart"][-1]["date"] == "2026-12-02"
    for query in ["period=custom&start_day=2026-12-03&end_day=2026-12-02", "period=unknown"]:
        assert client.get("/api/state?" + query, headers=admin).status_code == 422

