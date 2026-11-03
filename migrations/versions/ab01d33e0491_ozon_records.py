from alembic import op
import sqlalchemy as sa

revision = "ab01d33e0491"
down_revision = "f86c2b456710"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("ozon_records", sa.Column("client", sa.String(), primary_key=True),
                    sa.Column("kind", sa.String(), primary_key=True),
                    sa.Column("ref", sa.String(), primary_key=True),
                    sa.Column("data", sa.JSON(), nullable=False))


def downgrade():
    op.drop_table("ozon_records")
