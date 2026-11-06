"""Yandex catalog links and isolated synchronization journal."""
from alembic import op
import sqlalchemy as sa

revision = "bc12e44f1502"
down_revision = "ab01d33e0491"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("yandex_product_links",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("product_id", sa.Integer(), sa.ForeignKey("products.id"), nullable=False),
        sa.Column("business_id", sa.BigInteger(), nullable=False),
        sa.Column("offer_id", sa.String(255), nullable=False),
        sa.UniqueConstraint("business_id", "offer_id"))
    op.create_table("yandex_records",
        sa.Column("client", sa.String(), primary_key=True),
        sa.Column("kind", sa.String(), primary_key=True),
        sa.Column("ref", sa.String(), primary_key=True),
        sa.Column("data", sa.JSON(), nullable=False))


def downgrade():
    op.drop_table("yandex_records")
    op.drop_table("yandex_product_links")
