"""Daily demand forecasts, independent of financial and inventory ledgers."""
from alembic import op
import sqlalchemy as sa

revision = "ab20e882ab19"
down_revision = "ef45b77c4815"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("demand_forecasts",
        sa.Column("product_id", sa.Integer(), sa.ForeignKey("products.id"), primary_key=True),
        sa.Column("day", sa.String(10), primary_key=True),
        sa.Column("data", sa.JSON(), nullable=False))


def downgrade():
    op.drop_table("demand_forecasts")
