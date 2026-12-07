"""Product image storage reference."""
from alembic import op
import sqlalchemy as sa

revision = "de34a66b3704"
down_revision = "cd23f55a2603"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("products", sa.Column("photo_key", sa.String(250), nullable=True))


def downgrade():
    raise RuntimeError("Restore a verified backup before removing product photos.")
