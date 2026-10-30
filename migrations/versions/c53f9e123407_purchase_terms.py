"""CNY purchase terms, preserving existing RUB purchases."""
from alembic import op
import sqlalchemy as sa

revision = "c53f9e123407"
down_revision = "b42e8d012306"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("shipments", sa.Column("purchase_terms", sa.JSON(), nullable=True))
    op.add_column("shipment_items", sa.Column("unit_cny_minor", sa.BigInteger(), nullable=True))


def downgrade():
    op.drop_column("shipment_items", "unit_cny_minor")
    op.drop_column("shipments", "purchase_terms")
