"""Optional document reference for manual marketplace receipts."""
from alembic import op
import sqlalchemy as sa

revision = "cd23f55a2603"
down_revision = "bc12e44f1502"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("payouts", sa.Column("reference", sa.String(120), nullable=True))
    op.create_index("uq_payout_account_reference", "payouts", ["account_id", "reference"], unique=True)


def downgrade():
    raise RuntimeError("Restore a verified backup instead of removing receipt references.")
