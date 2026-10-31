from alembic import op
import sqlalchemy as sa
revision = "e75b1a345609"
down_revision = "d64a0f234508"
branch_labels = None
depends_on = None

def upgrade():
    op.add_column("shipments", sa.Column("extra_costs", sa.JSON(), nullable=True))

def downgrade():
    op.drop_column("shipments", "extra_costs")
