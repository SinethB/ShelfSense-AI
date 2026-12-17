from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request

from app.api.deps import DB, CurrentTenant, ManagerTenant, client_ip
from app.core.errors import Conflict, NotFound
from app.models import Recommendation
from app.schemas.core import Page, RecommendationDecision, RecommendationOut
from app.services import analytics
from app.services.tenancy import audit

router = APIRouter(prefix="/recommendations", tags=["replenishment"])


@router.get("", response_model=Page[RecommendationOut])
def list_recommendations(
    db: DB,
    tenant: CurrentTenant,
    status: Literal["pending", "approved", "dismissed", "superseded"] | None = "pending",
    rec_type: Literal["reorder", "transfer"] | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[RecommendationOut]:
    items, total = analytics.recommendations(db, tenant, status, rec_type, limit, offset)
    return Page(items=items, total=total, limit=limit, offset=offset)


def _decide(db, tenant, rec_id: uuid.UUID, decision: str, body: RecommendationDecision, ip: str | None) -> RecommendationOut:
    rec = db.get(Recommendation, rec_id, with_for_update=True)
    if not rec or rec.business_id != tenant.business_id:
        raise NotFound("Recommendation not found")
    if rec.status != "pending":
        raise Conflict(f"Recommendation is already {rec.status}")
    rec.status = decision
    rec.decided_by = tenant.user_id
    rec.decided_at = datetime.now(UTC)
    # ShelfSense never places purchase orders automatically: approval records the decision
    # for the owner to action with the supplier (out of scope for the first release).
    audit(
        db,
        tenant,
        f"recommendation.{decision}",
        "recommendation",
        rec.id,
        {"qty": str(rec.suggested_quantity), "type": rec.rec_type, "note": body.note},
        ip,
    )
    db.flush()
    items, _ = analytics.recommendations(db, tenant, None, None, 200, 0)
    return (
        next(i for i in items if i.id == rec.id)
        if any(i.id == rec.id for i in items)
        else RecommendationOut.model_validate(rec, from_attributes=True)
    )


@router.post("/{rec_id}/approve", response_model=RecommendationOut)
def approve(rec_id: uuid.UUID, body: RecommendationDecision, db: DB, tenant: ManagerTenant, request: Request) -> RecommendationOut:
    return _decide(db, tenant, rec_id, "approved", body, client_ip(request))


@router.post("/{rec_id}/dismiss", response_model=RecommendationOut)
def dismiss(rec_id: uuid.UUID, body: RecommendationDecision, db: DB, tenant: ManagerTenant, request: Request) -> RecommendationOut:
    return _decide(db, tenant, rec_id, "dismissed", body, client_ip(request))
