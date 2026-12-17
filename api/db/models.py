from datetime import datetime, timezone
from sqlalchemy import (
    Column,
    Index,
    Integer,
    BigInteger,
    String,
    Boolean,
    DateTime,
    ForeignKey,
    JSON,
    UniqueConstraint,
    CheckConstraint,
    Text,
    LargeBinary,
)
from sqlalchemy.orm import DeclarativeBase


def now():
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Row:
    id = Column(Integer, primary_key=True)
    created_at = Column(DateTime(timezone=True), default=now, nullable=False)


class User(Row, Base):
    __tablename__ = "users"
    telegram_id = Column(BigInteger, unique=True, nullable=False)
    name = Column(String(100), nullable=False)
    role = Column(String(20), nullable=False, default="user")
    active = Column(Boolean, nullable=False, default=True)


class Setting(Base):
    __tablename__ = "settings"
    key = Column(String, primary_key=True)
    value = Column(JSON, nullable=False)


class Product(Row, Base):
    photo_key = Column(String(250))
    __tablename__ = "products"
    name = Column(String(150), nullable=False)
    sku = Column(String(100), unique=True, nullable=False)
    weight_g = Column(Integer, nullable=False, default=0)
    length_mm = Column(Integer, nullable=False, default=0)
    width_mm = Column(Integer, nullable=False, default=0)
    height_mm = Column(Integer, nullable=False, default=0)
    target_days = Column(Integer, nullable=False, default=30)
    lead_days = Column(Integer, nullable=False, default=22)
    active = Column(Boolean, nullable=False, default=True)


class DemandForecast(Base):
    __tablename__ = "demand_forecasts"
    product_id = Column(ForeignKey("products.id"), primary_key=True)
    day = Column(String(10), primary_key=True)
    data = Column(JSON, nullable=False)


class Supplier(Row, Base):
    __tablename__ = "suppliers"
    name = Column(String(150), nullable=False, unique=True)


class Shipment(Row, Base):
    __tablename__ = "shipments"
    extra_costs = Column(JSON)
    delivery_terms = Column(JSON)
    purchase_terms = Column(JSON)
    number = Column(String(100), unique=True, nullable=False)
    supplier_id = Column(ForeignKey("suppliers.id"), nullable=False)
    ordered_at = Column(DateTime(timezone=True), nullable=False)
    received_at = Column(DateTime(timezone=True))
    status = Column(String, nullable=False, default="TRANSIT")
    delivery_minor = Column(BigInteger)
    direct_minor = Column(BigInteger, nullable=False, default=0)
    comment = Column(Text, default="")


class ShipmentItem(Row, Base):
    __tablename__ = "shipment_items"
    unit_cny_minor = Column(BigInteger)
    shipment_id = Column(ForeignKey("shipments.id"), nullable=False)
    product_id = Column(ForeignKey("products.id"), nullable=False)
    quantity = Column(Integer, nullable=False)
    received = Column(Integer)
    purchase_minor = Column(BigInteger, nullable=False)
    delivery_minor = Column(BigInteger, nullable=False, default=0)
    direct_minor = Column(BigInteger, nullable=False, default=0)
    weight_g = Column(Integer, nullable=False)
    length_mm = Column(Integer, nullable=False)
    width_mm = Column(Integer, nullable=False)
    height_mm = Column(Integer, nullable=False)
    __table_args__ = (
        CheckConstraint("quantity > 0 AND purchase_minor >= 0"),
        UniqueConstraint("shipment_id", "product_id"),
    )


class Batch(Row, Base):
    __tablename__ = "inventory_batches"
    product_id = Column(ForeignKey("products.id"), nullable=False)
    shipment_item_id = Column(ForeignKey("shipment_items.id"), unique=True)
    quantity = Column(Integer, nullable=False)
    total_cost_minor = Column(BigInteger, nullable=False)
    preliminary = Column(Boolean, nullable=False, default=True)
    received_at = Column(DateTime(timezone=True), nullable=False)
    __table_args__ = (CheckConstraint("quantity > 0 AND total_cost_minor >= 0"),)


class Marketplace(Base):
    __tablename__ = "marketplaces"
    id = Column(String, primary_key=True)
    name = Column(String, nullable=False)


class Account(Row, Base):
    __tablename__ = "marketplace_accounts"
    marketplace = Column(ForeignKey("marketplaces.id"), nullable=False)
    name = Column(String, nullable=False)
    __table_args__ = (UniqueConstraint("marketplace", "name"),)


class ProductMapping(Row, Base):
    __tablename__ = "marketplace_product_mappings"
    account_id = Column(ForeignKey("marketplace_accounts.id"), nullable=False)
    product_id = Column(ForeignKey("products.id"), nullable=False)
    external_sku = Column(String, nullable=False)
    external_product_id = Column(String)
    __table_args__ = (UniqueConstraint("account_id", "external_sku"),)


class Order(Row, Base):
    __tablename__ = "orders"
    account_id = Column(ForeignKey("marketplace_accounts.id"), nullable=False)
    external_order_id = Column(String)
    external_status = Column(String)
    external_created_at = Column(DateTime(timezone=True))
    external_updated_at = Column(DateTime(timezone=True))
    last_synced_at = Column(DateTime(timezone=True))
    sync_source = Column(String, nullable=False, default="manual")
    internal_status = Column(String, nullable=False, default="RESERVED")
    ordered_at = Column(DateTime(timezone=True), nullable=False)
    shipped_at = Column(DateTime(timezone=True))
    bought_at = Column(DateTime(timezone=True))
    cancelled_at = Column(DateTime(timezone=True))
    returned_at = Column(DateTime(timezone=True))
    original_minor = Column(BigInteger, nullable=False)
    actual_minor = Column(BigInteger)
    tax_base_minor = Column(BigInteger)
    finance_final = Column(Boolean, nullable=False, default=False)
    __table_args__ = (
        UniqueConstraint("account_id", "external_order_id"),
        CheckConstraint("original_minor >= 0"),
    )


class OrderItem(Row, Base):
    __tablename__ = "order_items"
    order_id = Column(ForeignKey("orders.id"), nullable=False)
    product_id = Column(ForeignKey("products.id"), nullable=False)
    quantity = Column(Integer, nullable=False)
    price_minor = Column(BigInteger, nullable=False)
    __table_args__ = (
        CheckConstraint("quantity > 0 AND price_minor >= 0"),
        UniqueConstraint("order_id", "product_id"),
    )


class Movement(Row, Base):
    __tablename__ = "inventory_movements"
    product_id = Column(ForeignKey("products.id"), nullable=False)
    batch_id = Column(ForeignKey("inventory_batches.id"))
    order_id = Column(ForeignKey("orders.id"))
    shipment_id = Column(ForeignKey("shipments.id"))
    location = Column(String, nullable=False)
    quantity = Column(Integer, nullable=False)
    reason = Column(String, nullable=False)
    actor_id = Column(ForeignKey("users.id"), nullable=False)
    comment = Column(Text, default="")
    __table_args__ = (CheckConstraint("quantity != 0"),)


class Allocation(Row, Base):
    __tablename__ = "fifo_allocations"
    order_item_id = Column(ForeignKey("order_items.id"), nullable=False)
    batch_id = Column(ForeignKey("inventory_batches.id"), nullable=False)
    quantity = Column(Integer, nullable=False)
    __table_args__ = (
        UniqueConstraint("order_item_id", "batch_id"),
        CheckConstraint("quantity > 0"),
    )


class OrderHistory(Row, Base):
    __tablename__ = "order_status_history"
    order_id = Column(ForeignKey("orders.id"), nullable=False)
    status = Column(String, nullable=False)
    actor_id = Column(ForeignKey("users.id"), nullable=False)


class Return(Row, Base):
    __tablename__ = "returns"
    order_id = Column(ForeignKey("orders.id"), nullable=False, unique=True)
    destination = Column(String, nullable=False)
    comment = Column(Text, default="")


class Expense(Row, Base):
    __tablename__ = "expenses"
    amount_minor = Column(BigInteger, nullable=False)
    category = Column(String, nullable=False)
    date = Column(DateTime(timezone=True), nullable=False)
    period_start = Column(DateTime(timezone=True))
    period_end = Column(DateTime(timezone=True))
    marketplace = Column(ForeignKey("marketplaces.id"))
    shipment_id = Column(ForeignKey("shipments.id"))
    rule = Column(String, nullable=False, default="revenue")
    comment = Column(Text, default="")
    voided = Column(Boolean, nullable=False, default=False)
    __table_args__ = (CheckConstraint("amount_minor > 0"),)


class ExpenseProduct(Base):
    __tablename__ = "expense_allocations"
    expense_id = Column(ForeignKey("expenses.id"), primary_key=True)
    product_id = Column(ForeignKey("products.id"), primary_key=True)


class FinancialTransaction(Row, Base):
    __tablename__ = "financial_transactions"
    order_id = Column(ForeignKey("orders.id"), nullable=False)
    kind = Column(String, nullable=False)
    amount_minor = Column(BigInteger, nullable=False)
    external_id = Column(String, unique=True)
    source = Column(String, nullable=False)


class Payout(Row, Base):
    __tablename__ = "payouts"
    account_id = Column(ForeignKey("marketplace_accounts.id"), nullable=False)
    amount_minor = Column(BigInteger, nullable=False)
    date = Column(DateTime(timezone=True), nullable=False)
    reference = Column(String(120))
    __table_args__ = (Index("uq_payout_account_reference", "account_id", "reference", unique=True),)


class PayoutOrder(Base):
    __tablename__ = "payout_orders"
    payout_id = Column(ForeignKey("payouts.id"), primary_key=True)
    order_id = Column(ForeignKey("orders.id"), primary_key=True, unique=True)


class Cash(Row, Base):
    __tablename__ = "cash_movements"
    amount_minor = Column(BigInteger, nullable=False)
    date = Column(DateTime(timezone=True), nullable=False)
    label = Column(String, nullable=False)
    expense_id = Column(ForeignKey("expenses.id"))
    shipment_id = Column(ForeignKey("shipments.id"))
    payout_id = Column(ForeignKey("payouts.id"))
    order_id = Column(ForeignKey("orders.id"))


class Document(Row, Base):
    __tablename__ = "documents"
    expense_id = Column(ForeignKey("expenses.id"), nullable=False)
    key = Column(String, nullable=False, unique=True)
    filename = Column(String, nullable=False)
    content_type = Column(String, nullable=False)
    size = Column(Integer, nullable=False)


class ShipmentDocument(Row, Base):
    __tablename__ = "shipment_documents"
    title = Column(String(200))
    shipment_id = Column(ForeignKey("shipments.id"), nullable=False, index=True)
    key = Column(String, nullable=False, unique=True)
    filename = Column(String, nullable=False)
    content_type = Column(String, nullable=False)
    size = Column(Integer, nullable=False)


class Audit(Row, Base):
    __tablename__ = "audit_log"
    actor_id = Column(ForeignKey("users.id"), nullable=False)
    entity = Column(String, nullable=False)
    entity_id = Column(Integer, nullable=False)
    action = Column(String, nullable=False)
    before = Column(JSON)
    after = Column(JSON)


class Integration(Base):
    __tablename__ = "integration_state"
    marketplace = Column(ForeignKey("marketplaces.id"), primary_key=True)
    process = Column(String, primary_key=True)
    status = Column(String, nullable=False, default="DISCONNECTED")
    cursor = Column(String)
    last_synced_at = Column(DateTime(timezone=True))
    error = Column(Text)


class OzonRecord(Base):
    __tablename__ = "ozon_records"
    client = Column(String, primary_key=True)
    kind = Column(String, primary_key=True)
    ref = Column(String, primary_key=True)
    data = Column(JSON, nullable=False)


class Command(Base):
    __tablename__ = "commands"
    key = Column(String, primary_key=True)
    actor_id = Column(ForeignKey("users.id"), nullable=False)
    request_hash = Column(String, nullable=False)
    result = Column(JSON, nullable=False)


class LabelDocument(Base):
    """Short-lived print cache, separate from the accounting ledger."""
    __tablename__ = "label_documents"
    id = Column(String(36), primary_key=True)
    order_id = Column(ForeignKey("orders.id"), nullable=False)
    actor_id = Column(ForeignKey("users.id"), nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    state = Column(String(20), nullable=False)
    context = Column(JSON, nullable=False)
    pdf = Column(LargeBinary)
    error = Column(Text)


# Keep metadata aligned with indexes introduced by migration f902ce58a712.
Index("ix_movement_product_location_batch", Movement.product_id, Movement.location, Movement.batch_id)
Index("ix_order_date", Order.ordered_at)
Index("ix_order_state", Order.internal_status)
Index("ix_item_order", OrderItem.order_id)
Index("ix_batch_fifo", Batch.product_id, Batch.received_at, Batch.id)
Index("ix_audit_entity", Audit.entity, Audit.entity_id, Audit.created_at)


class OzonLink(Row, Base):
    __tablename__ = "ozon_product_links"
    product_id = Column(ForeignKey("products.id"), nullable=False)
    client_id = Column(String, nullable=False)
    external_id = Column(BigInteger, nullable=False)
    offer_id = Column(String, nullable=False)
    __table_args__ = (UniqueConstraint("client_id", "external_id"),)


class YandexLink(Row, Base):
    __tablename__ = "yandex_product_links"
    product_id = Column(ForeignKey("products.id"), nullable=False)
    business_id = Column(BigInteger, nullable=False)
    offer_id = Column(String(255), nullable=False)
    __table_args__ = (UniqueConstraint("business_id", "offer_id"),)


class YandexRecord(Base):
    __tablename__ = "yandex_records"
    client = Column(String, primary_key=True)
    kind = Column(String, primary_key=True)
    ref = Column(String, primary_key=True)
    data = Column(JSON, nullable=False)
