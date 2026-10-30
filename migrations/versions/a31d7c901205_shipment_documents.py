"""Attach shipment documents without changing existing expense receipts."""
from alembic import op
import sqlalchemy as sa

revision = "a31d7c901205"
down_revision = "f902ce58a712"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "shipment_documents",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("shipment_id", sa.Integer(), sa.ForeignKey("shipments.id"), nullable=False),
        sa.Column("key", sa.String(), nullable=False, unique=True),
        sa.Column("filename", sa.String(), nullable=False),
        sa.Column("content_type", sa.String(), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
    )
    op.create_index("ix_shipment_documents_shipment_id", "shipment_documents", ["shipment_id"])


def downgrade():
    raise RuntimeError("Document migration is forward-only; restore a verified backup")
