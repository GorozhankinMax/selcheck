from alembic import op
import sqlalchemy as sa
revision="f86c2b456710"
down_revision="e75b1a345609"
branch_labels=None
depends_on=None

def upgrade():
    op.create_table("ozon_product_links",sa.Column("id",sa.Integer(),primary_key=True),sa.Column("created_at",sa.DateTime(timezone=True),nullable=False),sa.Column("product_id",sa.Integer(),sa.ForeignKey("products.id"),nullable=False),sa.Column("client_id",sa.String(),nullable=False),sa.Column("external_id",sa.BigInteger(),nullable=False),sa.Column("offer_id",sa.String(),nullable=False),sa.UniqueConstraint("client_id","external_id"))

def downgrade():
    op.drop_table("ozon_product_links")
