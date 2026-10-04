"""Real PostgreSQL gate. Run against a TEST database via TEST_POSTGRES_URL.
Uses isolated random schema; never drops an existing schema or database.
"""

import os, uuid
from concurrent.futures import ThreadPoolExecutor
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from api.db.models import Base, User, ShipmentItem, Account, Allocation
from api.bootstrap import seed
from api.services import catalog, shipments, orders, inventory
from api.services.common import rows
from api.db.session import lock


@pytest.mark.skipif(
    not os.getenv("TEST_POSTGRES_URL"),
    reason="Requires real PostgreSQL TEST_POSTGRES_URL",
)
def test_concurrent_postgres_fifo():
    url = os.environ["TEST_POSTGRES_URL"]
    schema = "test_" + uuid.uuid4().hex
    root = create_engine(url)
    with root.begin() as db:
        db.execute(text("CREATE SCHEMA " + schema))
    engine = create_engine(url, connect_args={"options": "-csearch_path=" + schema})
    Session = sessionmaker(engine, expire_on_commit=False)
    try:
        Base.metadata.create_all(engine)
        with Session.begin() as db:
            lock(db)
            seed(db)
            user = User(telegram_id=100, name="Test", role="admin")
            db.add(user)
            db.flush()
            uid = user.id
            catalog.product(db, user, {"name": "Test", "sku": "T"})
            sid = shipments.create(
                db,
                user,
                {
                    "number": "Test",
                    "supplier": "Test",
                    "items": [{"product_id": 1, "quantity": 1, "unit_cost": "100"}],
                },
            )["id"]
            shipments.receive(
                db,
                user,
                {
                    "id": sid,
                    "items": [{"id": rows(db, ShipmentItem)[0].id, "received": 1}],
                },
            )
            oid = orders.create(
                db,
                user,
                {
                    "account_id": rows(db, Account, marketplace="avito")[0].id,
                    "items": [{"product_id": 1, "quantity": 1, "price": "200"}],
                },
            )["id"]

        def send(_):
            with Session.begin() as db:
                lock(db)
                orders.ship(db, db.get(User, uid), {"ids": [oid]})

        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(send, range(2)))
        with Session() as db:
            assert (
                inventory.stock(db, 1)["OWN_WAREHOUSE"] == 0
                and len(rows(db, Allocation)) == 1
            )
    finally:
        engine.dispose()
        with root.begin() as db:
            db.execute(text("DROP SCHEMA " + schema + " CASCADE"))
        root.dispose()
