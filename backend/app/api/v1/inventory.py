from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Request, status

from app.api.deps import DB, CurrentTenant, ManagerTenant, client_ip
from app.schemas.core import InventoryBalanceOut, InventoryEventOut, Page, StockAdjustmentIn, TransferIn
from app.services import inventory

router = APIRouter(prefix="/inventory", tags=["inventory"])


@router.get("", response_model=Page[InventoryBalanceOut], summary="Inventory balances derived from the stock ledger")
def balances(
    db: DB,
    tenant: CurrentTenant,
    branch_id: uuid.UUID | None = None,
    product_id: uuid.UUID | None = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    low_cover: bool = False,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[InventoryBalanceOut]:
    items, total = inventory.balances(db, tenant, branch_id, product_id, q, limit, offset, low_cover)
    return Page(items=items, total=total, limit=limit, offset=offset)


@router.get("/movements", response_model=list[InventoryEventOut])
def movements(
    db: DB,
    tenant: CurrentTenant,
    product_id: uuid.UUID | None = None,
    branch_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[InventoryEventOut]:
    return [InventoryEventOut.model_validate(e) for e in inventory.movements(db, tenant, product_id, branch_id, limit)]


@router.post("/adjustments", response_model=InventoryEventOut, status_code=status.HTTP_201_CREATED, summary="Manual adjustment (audited)")
def adjust(data: StockAdjustmentIn, db: DB, tenant: ManagerTenant, request: Request) -> InventoryEventOut:
    return InventoryEventOut.model_validate(inventory.adjust(db, tenant, data, client_ip(request)))


@router.post("/transfers", response_model=list[InventoryEventOut], status_code=status.HTTP_201_CREATED)
def transfer(data: TransferIn, db: DB, tenant: ManagerTenant, request: Request) -> list[InventoryEventOut]:
    return [InventoryEventOut.model_validate(e) for e in inventory.transfer(db, tenant, data, client_ip(request))]
