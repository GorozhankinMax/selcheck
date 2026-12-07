"""Temporary marketplace label documents."""
from alembic import op
import sqlalchemy as sa
revision = "ef45b77c4815"
down_revision = "de34a66b3704"
branch_labels = None
depends_on = None

def upgrade():
    op.create_table("label_documents",
        sa.Column("id",sa.String(36),primary_key=True),
        sa.Column("order_id",sa.Integer(),sa.ForeignKey("orders.id"),nullable=False),
        sa.Column("actor_id",sa.Integer(),sa.ForeignKey("users.id"),nullable=False),
        sa.Column("expires_at",sa.DateTime(timezone=True),nullable=False),
        sa.Column("state",sa.String(20),nullable=False),
        sa.Column("context",sa.JSON(),nullable=False),
        sa.Column("pdf",sa.LargeBinary()),sa.Column("error",sa.Text()))

def downgrade():
    op.drop_table("label_documents")
