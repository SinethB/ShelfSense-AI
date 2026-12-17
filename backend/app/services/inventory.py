"""Inventory balances are always derived from the immutable movement ledger."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.api.deps import Tenant
from app.core.errors import DomainError, NotFound
from app.models import Branch, Category, InventoryEvent, Product, Sale
from app.schemas.core import InventoryBalanceOut, StockAdjustmentIn, TransferIn
from app.services.tenancy import audit

DEMAND_WINDOW_DAYS = 28


def as_of_date(db: Session, business_id: uuid.UUID) -> date:
    """Analytics reference date: the latest sales date in the data (falls back to today)."""
    latest = db.scalar(select(func.max(Sale.transaction_date)).where(Sale.business_id == business_id))
    return latest.date() if latest else datetime.now(UTC).date()


def balances(
    db: Session,
    tenant: Tenant,
    branch_id: uuid.UUID | None = None,
    product_id: uuid.UUID | None = None,
    q: str | None = None,
    limit: int = 100,
    offset: int = 0,
    only_low_cover: bool = False,
) -> tuple[list[InventoryBalanceOut], int]:
    ref = as_of_date(db, tenant.business_id)
    window_start = datetime.combine(ref - timedelta(days=DEMAND_WINDOW_DAYS - 1), datetime.min.time(), UTC)
    sold = case(
        (
            (InventoryEvent.event_type == "sale") & (InventoryEvent.occurred_at >= window_start),
            -InventoryEvent.quantity_delta,
        ),
        else_=0,
    )
    agg = (
        select(
            InventoryEvent.product_id,
            InventoryEvent.branch_id,
            func.sum(InventoryEvent.quantity_delta).label("qty"),
            (func.sum(sold) / DEMAND_WINDOW_DAYS).label("adr"),
        )
        .where(InventoryEvent.business_id == tenant.business_id)
        .group_by(InventoryEvent.product_id, InventoryEvent.branch_id)
        .subquery()
    )
    stmt = (
        select(
            agg.c.product_id,
            Product.sku,
            Product.name,
            Category.name.label("category"),
            agg.c.branch_id,
            Branch.code,
            agg.c.qty,
            agg.c.adr,
            Product.unit_cost,
        )
        .join(Product, Product.id == agg.c.product_id)
        .join(Branch, Branch.id == agg.c.branch_id)
        .outerjoin(Category, Category.id == Product.category_id)
    )
    if branch_id:
        stmt = stmt.where(agg.c.branch_id == branch_id)
    if product_id:
        stmt = stmt.where(agg.c.product_id == product_id)
    if q:
        like = f"%{q.strip()[:100]}%"
        stmt = stmt.where(Product.sku.ilike(like) | Product.name.ilike(like))
    if only_low_cover:
        stmt = stmt.where(agg.c.adr > 0, agg.c.qty / agg.c.adr < 14)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.execute(stmt.order_by(Product.sku, Branch.code).limit(limit).offset(offset)).all()
    out = []
    for r in rows:
        qty = float(r.qty or 0)
        adr = float(r.adr or 0)
        out.append(
            InventoryBalanceOut(
                product_id=r.product_id,
                sku=r.sku,
                name=r.name,
                category=r.category,
                branch_id=r.branch_id,
                branch_code=r.code,
                quantity=round(qty, 3),
                stock_value=round(max(qty, 0) * float(r.unit_cost or 0), 2),
                avg_daily_demand=round(adr, 3),
                days_of_cover=round(qty / adr, 1) if adr > 0 else None,
            )
        )
    return out, total


def _check_refs(db: Session, tenant: Tenant, branch_ids: list[uuid.UUID], product_id: uuid.UUID) -> Product:
    product = db.get(Product, product_id)
    if product is None or product.business_id != tenant.business_id:
        raise NotFound("Product not found")
    for bid in branch_ids:
        b = db.get(Branch, bid)
        if b is None or b.business_id != tenant.business_id:
            raise NotFound("Branch not found")
    return product


def current_quantity(db: Session, business_id: uuid.UUID, branch_id: uuid.UUID, product_id: uuid.UUID) -> float:
    q = db.scalar(
        select(func.coalesce(func.sum(InventoryEvent.quantity_delta), 0)).where(
            InventoryEvent.business_id == business_id,
            InventoryEvent.branch_id == branch_id,
            InventoryEvent.product_id == product_id,
        )
    )
    return float(q or 0)


def adjust(db: Session, tenant: Tenant, data: StockAdjustmentIn, ip: str | None) -> InventoryEvent:
    if data.quantity_delta == 0:
        raise DomainError("Adjustment quantity cannot be zero")
    product = _check_refs(db, tenant, [data.branch_id], data.product_id)
    event = InventoryEvent(
        business_id=tenant.business_id,
        branch_id=data.branch_id,
        product_id=data.product_id,
        event_type=data.event_type,
        quantity_delta=data.quantity_delta,
        unit_cost=product.unit_cost,
        reference_type="manual",
        note=data.reason,
        created_by=tenant.user_id,
        occurred_at=datetime.now(UTC),
    )
    db.add(event)
    db.flush()
    audit(
        db,
        tenant,
        f"inventory.{data.event_type}",
        "inventory_event",
        event.id,
        {"product": product.sku, "branch_id": str(data.branch_id), "delta": str(data.quantity_delta), "reason": data.reason},
        ip,
    )
    return event


def transfer(db: Session, tenant: Tenant, data: TransferIn, ip: str | None) -> list[InventoryEvent]:
    if data.from_branch_id == data.to_branch_id:
        raise DomainError("Source and destination branches must differ")
    product = _check_refs(db, tenant, [data.from_branch_id, data.to_branch_id], data.product_id)
    available = current_quantity(db, tenant.business_id, data.from_branch_id, data.product_id)
    if float(data.quantity) > available:
        raise DomainError(f"Only {available:g} {product.unit} available at the source branch")
    now = datetime.now(UTC)
    ref = uuid.uuid4()
    events = [
        InventoryEvent(
            business_id=tenant.business_id,
            branch_id=data.from_branch_id,
            product_id=data.product_id,
            event_type="transfer_out",
            quantity_delta=-data.quantity,
            unit_cost=product.unit_cost,
            reference_type="transfer",
            reference_id=ref,
            note=data.note,
            created_by=tenant.user_id,
            occurred_at=now,
        ),
        InventoryEvent(
            business_id=tenant.business_id,
            branch_id=data.to_branch_id,
            product_id=data.product_id,
            event_type="transfer_in",
            quantity_delta=data.quantity,
            unit_cost=product.unit_cost,
            reference_type="transfer",
            reference_id=ref,
            note=data.note,
            created_by=tenant.user_id,
            occurred_at=now,
        ),
    ]
    db.add_all(events)
    db.flush()
    audit(db, tenant, "inventory.transfer", "transfer", ref, {"product": product.sku, "qty": str(data.quantity)}, ip)
    return events


def movements(db: Session, tenant: Tenant, product_id: uuid.UUID | None, branch_id: uuid.UUID | None, limit: int) -> list[InventoryEvent]:
    stmt = select(InventoryEvent).where(InventoryEvent.business_id == tenant.business_id)
    if product_id:
        stmt = stmt.where(InventoryEvent.product_id == product_id)
    if branch_id:
        stmt = stmt.where(InventoryEvent.branch_id == branch_id)
    return list(db.scalars(stmt.order_by(InventoryEvent.occurred_at.desc()).limit(limit)))
