"""Human readable titles for shipment documents."""
from alembic import op
import sqlalchemy as sa
revision = "b42e8d012306"
down_revision = "a31d7c901205"
branch_labels = None
depends_on = None

def upgrade():
    op.add_column("shipment_documents", sa.Column("title", sa.String(200), nullable=True))

def downgrade():
    raise RuntimeError("Forward-only migration")
