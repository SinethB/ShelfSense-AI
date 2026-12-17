from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, BigMoney, Money, Qty, TenantOwned, Timestamped

EVENT_TYPES = (
    "opening_balance",
    "sale",
    "return",
    "purchase_receipt",
    "adjustment",
    "transfer_in",
    "transfer_out",
    "correction",
)


def _fk(table: str, ondelete: str = "RESTRICT") -> ForeignKey:
    return ForeignKey(f"{table}.id", ondelete=ondelete)


class Sale(Base, TenantOwned, Timestamped):
    """Transaction header. One invoice may contain many line items."""

    __tablename__ = "sales"
    __table_args__ = (
        UniqueConstraint("business_id", "branch_id", "invoice_number", name="uq_sale_invoice"),
        Index("idx_sales_business_date", "business_id", "transaction_date"),
    )
    branch_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), _fk("branches"))
    invoice_number: Mapped[str] = mapped_column(String(100))
    transaction_date: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    customer_reference: Mapped[str | None] = mapped_column(String(100))  # never sent to the LLM
    total_value: Mapped[Decimal | None] = mapped_column(BigMoney)
    import_job_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), _fk("import_jobs", "SET NULL"))


class SaleItem(Base, TenantOwned):
    __tablename__ = "sale_items"
    __table_args__ = (Index("idx_sale_items_product", "business_id", "product_id"),)
    sale_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), _fk("sales", "CASCADE"), index=True)
    product_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), _fk("products"))
    quantity: Mapped[Decimal] = mapped_column(Qty)  # negative = return
    unit_price: Mapped[Decimal | None] = mapped_column(Money)
    discount_value: Mapped[Decimal] = mapped_column(Money, default=0, server_default="0")
    net_value: Mapped[Decimal | None] = mapped_column(BigMoney)


class InventoryEvent(Base, TenantOwned, Timestamped):
    """Immutable stock-movement ledger. Balances are derived, never overwritten.

    UPDATE/DELETE are blocked by a database trigger; mistakes are fixed with a
    compensating ``correction`` event so the audit trail stays complete.
    """

    __tablename__ = "inventory_events"
    __table_args__ = (
        CheckConstraint(f"event_type IN {EVENT_TYPES}", name="ck_inventory_event_type"),
        Index("idx_inventory_product_branch", "business_id", "product_id", "branch_id", "occurred_at"),
    )
    branch_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), _fk("branches"))
    product_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), _fk("products"))
    event_type: Mapped[str] = mapped_column(String(40))
    quantity_delta: Mapped[Decimal] = mapped_column(Qty)
    unit_cost: Mapped[Decimal | None] = mapped_column(Money)
    reference_type: Mapped[str | None] = mapped_column(String(40))
    reference_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    note: Mapped[str | None] = mapped_column(String(500))
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class StockSnapshot(Base, TenantOwned, Timestamped):
    """Periodic physical count, used to reconcile against the ledger."""

    __tablename__ = "stock_snapshots"
    __table_args__ = (UniqueConstraint("business_id", "branch_id", "product_id", "snapshot_date", name="uq_stock_snapshot"),)
    branch_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), _fk("branches"))
    product_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), _fk("products"))
    snapshot_date: Mapped[date] = mapped_column(Date)
    quantity: Mapped[Decimal] = mapped_column(Qty)
    ledger_quantity: Mapped[Decimal | None] = mapped_column(Qty)
    import_job_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), _fk("import_jobs", "SET NULL"))


class PurchaseOrder(Base, TenantOwned, Timestamped):
    __tablename__ = "purchase_orders"
    __table_args__ = (
        UniqueConstraint("business_id", "po_number", name="uq_po_number"),
        CheckConstraint("status IN ('draft','confirmed','received','cancelled')", name="ck_po_status"),
    )
    branch_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), _fk("branches"))
    supplier_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), _fk("suppliers", "SET NULL"))
    po_number: Mapped[str] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(20), default="confirmed")
    order_date: Mapped[date] = mapped_column(Date)
    expected_date: Mapped[date | None] = mapped_column(Date)
    received_date: Mapped[date | None] = mapped_column(Date)


class PurchaseOrderItem(Base, TenantOwned):
    __tablename__ = "purchase_order_items"
    purchase_order_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), _fk("purchase_orders", "CASCADE"), index=True)
    product_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), _fk("products"))
    quantity: Mapped[Decimal] = mapped_column(Qty)
    received_quantity: Mapped[Decimal] = mapped_column(Qty, default=0, server_default="0")
    unit_cost: Mapped[Decimal | None] = mapped_column(Money)
