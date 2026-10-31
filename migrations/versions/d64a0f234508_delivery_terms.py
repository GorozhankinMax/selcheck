from alembic import op
import sqlalchemy as sa
revision = "d64a0f234508"
down_revision = "c53f9e123407"
branch_labels = None
depends_on = None

def upgrade():
    op.add_column("shipments", sa.Column("delivery_terms", sa.JSON(), nullable=True))

def downgrade():
    op.drop_column("shipments", "delivery_terms")
