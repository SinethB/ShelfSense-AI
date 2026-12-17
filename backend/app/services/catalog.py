from __future__ import annotations

import uuid

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.api.deps import Tenant
from app.core.errors import Conflict, NotFound
from app.models import Category, InventoryEvent, Product, ProductSegment, Supplier
from app.schemas.core import ProductCreate, ProductOut, ProductUpdate, SupplierCreate
from app.services.tenancy import audit


def get_or_create_category(db: Session, business_id: uuid.UUID, name: str | None) -> uuid.UUID | None:
    if not name:
        return None
    name = name.strip()
    cid = db.scalar(select(Category.id).where(Category.business_id == business_id, Category.name == name))
    if cid:
        return cid
    cat = Category(business_id=business_id, name=name)
    db.add(cat)
    db.flush()
    return cat.id


def _to_out(p: Product, category: str | None, stock: float | None = None, segment: str | None = None) -> ProductOut:
    return ProductOut(
        id=p.id,
        sku=p.sku,
        name=p.name,
        category=category,
        brand=p.brand,
        unit=p.unit,
        attributes=p.attributes,
        selling_price=p.selling_price,
        unit_cost=p.unit_cost,
        lead_time_days=p.lead_time_days,
        minimum_order_qty=p.minimum_order_qty,
        pack_size=p.pack_size,
        is_active=p.is_active,
        stock_on_hand=stock,
        segment=segment,
    )


def list_products(
    db: Session, tenant: Tenant, q: str | None, category: str | None, limit: int, offset: int
) -> tuple[list[ProductOut], int]:
    stock = (
        select(InventoryEvent.product_id, func.sum(InventoryEvent.quantity_delta).label("qty"))
        .where(InventoryEvent.business_id == tenant.business_id)
        .group_by(InventoryEvent.product_id)
        .subquery()
    )
    latest_seg = (
        select(ProductSegment.product_id, ProductSegment.segment)
        .where(ProductSegment.business_id == tenant.business_id)
        .distinct(ProductSegment.product_id)
        .order_by(ProductSegment.product_id, ProductSegment.created_at.desc())
        .subquery()
    )
    stmt = (
        select(Product, Category.name, stock.c.qty, latest_seg.c.segment)
        .outerjoin(Category, Category.id == Product.category_id)
        .outerjoin(stock, stock.c.product_id == Product.id)
        .outerjoin(latest_seg, latest_seg.c.product_id == Product.id)
        .where(Product.business_id == tenant.business_id)
    )
    if q:
        like = f"%{q.strip()[:100]}%"
        stmt = stmt.where(or_(Product.sku.ilike(like), Product.name.ilike(like), Product.brand.ilike(like)))
    if category:
        stmt = stmt.where(Category.name == category)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.execute(stmt.order_by(Product.sku).limit(limit).offset(offset)).all()
    return [_to_out(p, c, float(s) if s is not None else 0.0, seg) for p, c, s, seg in rows], total


def get_product(db: Session, tenant: Tenant, product_id: uuid.UUID) -> ProductOut:
    row = db.execute(
        select(Product, Category.name)
        .outerjoin(Category, Category.id == Product.category_id)
        .where(Product.id == product_id, Product.business_id == tenant.business_id)
    ).first()
    if row is None:
        raise NotFound("Product not found")
    return _to_out(row[0], row[1])


def create_product(db: Session, tenant: Tenant, data: ProductCreate, ip: str | None) -> ProductOut:
    sku = data.sku.upper()
    if db.scalar(select(Product.id).where(Product.business_id == tenant.business_id, Product.sku == sku)):
        raise Conflict(f"SKU '{sku}' already exists")
    payload = data.model_dump(exclude={"category", "sku"})
    product = Product(
        business_id=tenant.business_id,
        sku=sku,
        category_id=get_or_create_category(db, tenant.business_id, data.category),
        **payload,
    )
    db.add(product)
    db.flush()
    audit(db, tenant, "product.create", "product", product.id, {"sku": sku}, ip)
    return _to_out(product, data.category)


def update_product(db: Session, tenant: Tenant, product_id: uuid.UUID, data: ProductUpdate, ip: str | None) -> ProductOut:
    product = db.get(Product, product_id)
    if product is None or product.business_id != tenant.business_id:
        raise NotFound("Product not found")
    changes = data.model_dump(exclude_unset=True)
    if "category" in changes:
        product.category_id = get_or_create_category(db, tenant.business_id, changes.pop("category"))
    for k, v in changes.items():
        setattr(product, k, v)
    audit(db, tenant, "product.update", "product", product.id, {k: str(v) for k, v in changes.items()}, ip)
    db.flush()
    return get_product(db, tenant, product_id)


def list_categories(db: Session, tenant: Tenant) -> list[str]:
    return list(db.scalars(select(Category.name).where(Category.business_id == tenant.business_id).order_by(Category.name)))


def list_suppliers(db: Session, tenant: Tenant) -> list[Supplier]:
    return list(db.scalars(select(Supplier).where(Supplier.business_id == tenant.business_id).order_by(Supplier.name)))


def create_supplier(db: Session, tenant: Tenant, data: SupplierCreate, ip: str | None) -> Supplier:
    if db.scalar(select(Supplier.id).where(Supplier.business_id == tenant.business_id, Supplier.code == data.code)):
        raise Conflict(f"Supplier code '{data.code}' already exists")
    s = Supplier(business_id=tenant.business_id, **data.model_dump())
    db.add(s)
    db.flush()
    audit(db, tenant, "supplier.create", "supplier", s.id, {"code": data.code}, ip)
    return s
