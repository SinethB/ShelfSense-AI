from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Request, status

from app.api.deps import DB, CurrentTenant, ManagerTenant, client_ip
from app.schemas.core import Page, ProductCreate, ProductOut, ProductUpdate, SupplierCreate, SupplierOut
from app.services import catalog

router = APIRouter(tags=["products & suppliers"])


@router.get("/products", response_model=Page[ProductOut])
def list_products(
    db: DB,
    tenant: CurrentTenant,
    q: Annotated[str | None, Query(max_length=100)] = None,
    category: Annotated[str | None, Query(max_length=120)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[ProductOut]:
    items, total = catalog.list_products(db, tenant, q, category, limit, offset)
    return Page(items=items, total=total, limit=limit, offset=offset)


@router.post("/products", response_model=ProductOut, status_code=status.HTTP_201_CREATED)
def create_product(data: ProductCreate, db: DB, tenant: ManagerTenant, request: Request) -> ProductOut:
    return catalog.create_product(db, tenant, data, client_ip(request))


@router.get("/products/categories", response_model=list[str])
def categories(db: DB, tenant: CurrentTenant) -> list[str]:
    return catalog.list_categories(db, tenant)


@router.get("/products/{product_id}", response_model=ProductOut)
def get_product(product_id: uuid.UUID, db: DB, tenant: CurrentTenant) -> ProductOut:
    return catalog.get_product(db, tenant, product_id)


@router.patch("/products/{product_id}", response_model=ProductOut)
def update_product(product_id: uuid.UUID, data: ProductUpdate, db: DB, tenant: ManagerTenant, request: Request) -> ProductOut:
    return catalog.update_product(db, tenant, product_id, data, client_ip(request))


@router.get("/suppliers", response_model=list[SupplierOut])
def list_suppliers(db: DB, tenant: CurrentTenant) -> list[SupplierOut]:
    return [SupplierOut.model_validate(s) for s in catalog.list_suppliers(db, tenant)]


@router.post("/suppliers", response_model=SupplierOut, status_code=status.HTTP_201_CREATED)
def create_supplier(data: SupplierCreate, db: DB, tenant: ManagerTenant, request: Request) -> SupplierOut:
    return SupplierOut.model_validate(catalog.create_supplier(db, tenant, data, client_ip(request)))
