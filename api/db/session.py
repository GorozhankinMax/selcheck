import os
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

URL = os.getenv(
    "DATABASE_URL", "postgresql+psycopg://selcheck:selcheck@localhost:5432/selcheck"
)
# Railway supplies the standard PostgreSQL scheme; use our installed psycopg 3 driver.
if URL.startswith(("postgres://", "postgresql://")):
    URL = "postgresql+psycopg://" + URL.split("://", 1)[1]
engine = create_engine(URL, pool_pre_ping=True)
Session = sessionmaker(engine, expire_on_commit=False)


def lock(db):
    # One transaction-scoped advisory lock serializes two operators and future sync workers.
    # Every writing entry point must acquire it before reading mutable business state.
    if db.bind.dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(73100401)"))
    else:
        db.execute(text("BEGIN IMMEDIATE"))
