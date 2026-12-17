from __future__ import annotations

import uuid
from decimal import Decimal

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Integer, Numeric, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import JSON, Base, Money, Qty, TenantOwned, Timestamped


class Category(Base, TenantOwned, Timestamped):
    __tablename__ = "categories"
    __table_args__ = (UniqueConstraint("business_id", "name", name="uq_category_name"),)
    name: Mapped[str] = mapped_column(String(120))


class Supplier(Base, TenantOwned, Timestamped):
    __tablename__ = "suppliers"
    __table_args__ = (UniqueConstraint("business_id", "code", name="uq_supplier_code"),)
    code: Mapped[str] = mapped_column(String(50))
    name: Mapped[str] = mapped_column(String(200))
    contact_email: Mapped[str | None] = mapped_column(String(320))
    phone: Mapped[str | None] = mapped_column(String(40))
    default_lead_time_days: Mapped[int | None] = mapped_column(Integer)
    lead_time_std_days: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))


class Product(Base, TenantOwned, Timestamped):
    """SKU master. ``sku`` is unique within a business, not globally."""

    __tablename__ = "products"
    __table_args__ = (
        UniqueConstraint("business_id", "sku", name="uq_product_sku"),
        CheckConstraint("selling_price IS NULL OR selling_price >= 0", name="ck_product_price"),
        CheckConstraint("unit_cost IS NULL OR unit_cost >= 0", name="ck_product_cost"),
        CheckConstraint("lead_time_days IS NULL OR lead_time_days >= 0", name="ck_product_lead_time"),
    )
    sku: Mapped[str] = mapped_column(String(100))
    name: Mapped[str] = mapped_column(String(250))
    category_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("categories.id", ondelete="SET NULL"))
    brand: Mapped[str | None] = mapped_column(String(120))
    unit: Mapped[str] = mapped_column(String(30))
    attributes: Mapped[dict | None] = mapped_column(JSON)  # variant info: size, colour, grade ...
    selling_price: Mapped[Decimal | None] = mapped_column(Money)
    unit_cost: Mapped[Decimal | None] = mapped_column(Money)
    lead_time_days: Mapped[int | None] = mapped_column(Integer)
    lead_time_std_days: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    minimum_order_qty: Mapped[Decimal | None] = mapped_column(Qty)
    pack_size: Mapped[Decimal | None] = mapped_column(Qty)
    primary_supplier_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("suppliers.id", ondelete="SET NULL"))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
