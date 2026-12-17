"""Dashboard, sales metrics, forecasts and inventory intelligence."""

from __future__ import annotations

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.api.deps import DB, CurrentTenant, ManagerTenant, client_ip, rate_limited
from app.core.errors import Conflict
from app.models import ModelRegistry, ModelRun
from app.schemas.core import (
    AnomalyOut,
    DashboardOut,
    ForecastSeriesOut,
    ForecastSummaryRow,
    ModelRunOut,
    Page,
    SegmentOut,
    StockoutRiskOut,
)
from app.services import analytics
from app.services.tenancy import audit
from app.workers.prediction_jobs import PIPELINE, queue_run, run_in_background

router = APIRouter(tags=["analytics & intelligence"])


@router.get("/dashboard/summary", response_model=DashboardOut)
def dashboard(db: DB, tenant: CurrentTenant, days: Annotated[int, Query(ge=7, le=365)] = 30) -> DashboardOut:
    return analytics.dashboard(db, tenant, days)


@router.get("/sales/summary")
def sales_summary(db: DB, tenant: CurrentTenant, days: Annotated[int, Query(ge=1, le=365)] = 30) -> dict:
    from app.ai.tools import branch_comparison, sales_summary

    return {
        "summary": sales_summary(db, tenant.business_id, days).to_dict(),
        "branches": branch_comparison(db, tenant.business_id, days).to_dict(),
    }


class RunRequest(BaseModel):
    budget: Annotated[float, Field(gt=0)] | None = None


@router.post(
    "/ml/forecast/run",
    response_model=ModelRunOut,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(rate_limited("ml", "rate_limit_ml_per_hour", 3600))],
    summary="Queue the intelligence pipeline (forecasts, risk, anomalies, segments, replenishment)",
)
def run_models(body: RunRequest, db: DB, tenant: ManagerTenant, background: BackgroundTasks, request: Request) -> ModelRunOut:
    active = db.scalar(
        select(func.count())
        .select_from(ModelRun)
        .where(
            ModelRun.business_id == tenant.business_id,
            ModelRun.model_name == PIPELINE,
            ModelRun.run_status.in_(["queued", "running"]),
            ModelRun.id.isnot(None),
        )
    )
    if active:
        raise Conflict("A model run is already in progress")
    run = queue_run(db, tenant.business_id, tenant.user_id)
    audit(db, tenant, "ml.run", "model_run", run.id, {"budget": body.budget}, client_ip(request))
    db.commit()  # make the run visible before the background task starts
    background.add_task(run_in_background, tenant.business_id, run.id, tenant.user_id, body.budget)
    return ModelRunOut.model_validate(run)


@router.get("/ml/runs", response_model=list[ModelRunOut])
def runs(db: DB, tenant: CurrentTenant, limit: Annotated[int, Query(ge=1, le=50)] = 10) -> list[ModelRunOut]:
    rows = db.scalars(
        select(ModelRun).where(ModelRun.business_id == tenant.business_id).order_by(ModelRun.started_at.desc().nullsfirst()).limit(limit)
    )
    return [ModelRunOut.model_validate(r) for r in rows]


@router.get("/ml/runs/{run_id}", response_model=ModelRunOut)
def get_run(run_id: uuid.UUID, db: DB, tenant: CurrentTenant) -> ModelRunOut:
    from app.core.errors import NotFound

    run = db.get(ModelRun, run_id)
    if not run or run.business_id != tenant.business_id:
        raise NotFound("Run not found")
    return ModelRunOut.model_validate(run)


@router.get("/ml/registry")
def registry(db: DB, tenant: CurrentTenant) -> list[dict]:
    rows = db.scalars(
        select(ModelRegistry).where(ModelRegistry.business_id == tenant.business_id).order_by(ModelRegistry.created_at.desc()).limit(20)
    )
    return [
        {
            "model_name": r.model_name,
            "model_version": r.model_version,
            "algorithm": r.algorithm,
            "training_period": [str(r.training_period_start), str(r.training_period_end)],
            "feature_set_version": r.feature_set_version,
            "metrics": r.metrics,
            "deployment_status": r.deployment_status,
            "approval_status": r.approval_status,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]


@router.get("/ml/forecast", response_model=Page[ForecastSummaryRow], summary="7/14/30-day demand forecasts per SKU and branch")
def forecasts(
    db: DB,
    tenant: CurrentTenant,
    branch_id: uuid.UUID | None = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[ForecastSummaryRow]:
    items, total = analytics.forecast_summary(db, tenant, branch_id, q, limit, offset)
    return Page(items=items, total=total, limit=limit, offset=offset)


@router.get("/ml/forecast/{product_id}/{branch_id}", response_model=ForecastSeriesOut)
def forecast_detail(product_id: uuid.UUID, branch_id: uuid.UUID, db: DB, tenant: CurrentTenant) -> ForecastSeriesOut:
    return analytics.forecast_series(db, tenant, product_id, branch_id)


@router.get("/ml/anomalies", response_model=list[AnomalyOut])
def anomalies(
    db: DB,
    tenant: CurrentTenant,
    status_filter: Annotated[Literal["open", "acknowledged", "dismissed"] | None, Query(alias="status")] = "open",
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> list[AnomalyOut]:
    return analytics.anomalies(db, tenant, status_filter, limit)


class AnomalyStatus(BaseModel):
    status: Literal["acknowledged", "dismissed", "open"]


@router.patch("/ml/anomalies/{anomaly_id}", status_code=status.HTTP_204_NO_CONTENT)
def update_anomaly(anomaly_id: uuid.UUID, body: AnomalyStatus, db: DB, tenant: ManagerTenant, request: Request) -> None:
    analytics.set_anomaly_status(db, tenant, anomaly_id, body.status)
    audit(db, tenant, f"anomaly.{body.status}", "anomaly", anomaly_id, None, client_ip(request))


@router.get("/ml/segments", response_model=list[SegmentOut])
def segments(
    db: DB,
    tenant: CurrentTenant,
    segment: Annotated[str | None, Query(max_length=50)] = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 500,
) -> list[SegmentOut]:
    return analytics.segments(db, tenant, segment, limit)


@router.get("/ml/stockout-risk", response_model=list[StockoutRiskOut])
def stockout_risk(
    db: DB,
    tenant: CurrentTenant,
    level: Annotated[list[Literal["critical", "high", "medium", "low"]] | None, Query()] = None,
    branch_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[StockoutRiskOut]:
    return analytics.stockout_risks(db, tenant, limit, tuple(level) if level else None, branch_id)
