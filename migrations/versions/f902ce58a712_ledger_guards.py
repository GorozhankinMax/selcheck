"""Indexes and immutable accounting journal enforcement on PostgreSQL."""

from alembic import op
import sqlalchemy as sa

revision = "f902ce58a712"
down_revision = "e007f49ac093"
branch_labels = None
depends_on = None


def upgrade():
    op.create_index(
        "ix_movement_product_location_batch",
        "inventory_movements",
        ["product_id", "location", "batch_id"],
    )
    op.create_index("ix_order_date", "orders", ["ordered_at"])
    op.create_index("ix_order_state", "orders", ["internal_status"])
    op.create_index("ix_item_order", "order_items", ["order_id"])
    op.create_index(
        "ix_batch_fifo", "inventory_batches", ["product_id", "received_at", "id"]
    )
    op.create_index(
        "ix_audit_entity", "audit_log", ["entity", "entity_id", "created_at"]
    )
    if op.get_bind().dialect.name == "postgresql":
        op.execute(
            """CREATE FUNCTION reject_ledger_mutation() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN RAISE EXCEPTION 'Accounting journal is append-only'; END; $$"""
        )
        for table in [
            "inventory_movements",
            "audit_log",
            "order_status_history",
            "cash_movements",
            "fifo_allocations",
            "financial_transactions",
        ]:
            op.execute(
                f"CREATE TRIGGER immutable_{table} BEFORE UPDATE OR DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION reject_ledger_mutation()"
            )


def downgrade():
    raise RuntimeError(
        "Ledger migrations are forward-only. Restore a verified backup instead."
    )
