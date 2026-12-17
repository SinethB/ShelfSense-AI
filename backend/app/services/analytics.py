"""Dashboard KPIs and read models for intelligence outputs."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session, aliased

from app.api.deps import Tenant
from app.core.errors import NotFound
from app.models import (
    Anomaly,
    Branch,
    Business,
    Category,
    Forecast,
    ForecastExplanation,
    InventoryEvent,
    ModelRun,
    Product,
    ProductSegment,
    Recommendation,
    Sale,
    SaleItem,
    StockoutPrediction,
)
from app.schemas.core import (
    KPI,
    AnomalyOut,
    BranchPerformance,
    DashboardOut,
    ForecastPoint,
    ForecastSeriesOut,
    ForecastSummaryRow,
    RecommendationOut,
    SegmentOut,
    StockoutRiskOut,
    TrendPoint,
)
from app.services.inventory import as_of_date


def latest_run_id(db: Session, bid: uuid.UUID) -> uuid.UUID | None:
    return db.scalar(
        select(ModelRun.id)
        .where(ModelRun.business_id == bid, ModelRun.run_status == "succeeded")
        .order_by(ModelRun.completed_at.desc())
        .limit(1)
    )


def _bounds(ref, days: int, offset: int = 0) -> tuple[datetime, datetime]:
    end = datetime.combine(ref - timedelta(days=offset), datetime.max.time(), UTC)
    return end - timedelta(days=days) + timedelta(microseconds=1), end


def dashboard(db: Session, tenant: Tenant, days: int = 30) -> DashboardOut:
    bid = tenant.business_id
    business = db.get(Business, bid)
    ref = as_of_date(db, bid)
    s, e = _bounds(ref, days)
    ps, pe = _bounds(ref, days, days)

    def sales_between(a: datetime, b: datetime) -> float:
        return float(
            db.scalar(
                select(func.coalesce(func.sum(Sale.total_value), 0)).where(Sale.business_id == bid, Sale.transaction_date.between(a, b))
            )
            or 0
        )

    sales_now, sales_prev = sales_between(s, e), sales_between(ps, pe)
    cogs = float(
        db.scalar(
            select(func.coalesce(func.sum(SaleItem.quantity * func.coalesce(Product.unit_cost, 0)), 0))
            .join(Sale, Sale.id == SaleItem.sale_id)
            .join(Product, Product.id == SaleItem.product_id)
            .where(SaleItem.business_id == bid, Sale.transaction_date.between(s, e))
        )
        or 0
    )

    per_series = (
        select(InventoryEvent.branch_id, InventoryEvent.product_id, func.sum(InventoryEvent.quantity_delta).label("q"))
        .where(InventoryEvent.business_id == bid)
        .group_by(InventoryEvent.branch_id, InventoryEvent.product_id)
        .subquery()
    )
    stock_value = float(
        db.scalar(
            select(func.coalesce(func.sum(func.greatest(per_series.c.q, 0) * func.coalesce(Product.unit_cost, 0)), 0))
            .select_from(per_series)
            .join(Product, Product.id == per_series.c.product_id)
        )
        or 0
    )
    products = db.scalar(select(func.count()).select_from(Product).where(Product.business_id == bid, Product.is_active.is_(True))) or 0
    run = latest_run_id(db, bid)
    risk_count = (
        db.scalar(
            select(func.count())
            .select_from(StockoutPrediction)
            .where(
                StockoutPrediction.business_id == bid,
                StockoutPrediction.run_id == run,
                StockoutPrediction.risk_level.in_(["critical", "high"]),
            )
        )
        or 0
    )
    slow_value = (
        float(
            db.scalar(
                select(func.coalesce(func.sum(func.greatest(per_series.c.q, 0) * func.coalesce(Product.unit_cost, 0)), 0))
                .select_from(per_series)
                .join(Product, Product.id == per_series.c.product_id)
                .join(ProductSegment, (ProductSegment.product_id == Product.id) & (ProductSegment.run_id == run))
                .where(ProductSegment.segment.in_(["Slow movers", "Dormant products"]))
            )
            or 0
        )
        if run
        else None
    )
    pending = db.execute(
        select(func.count(), func.coalesce(func.sum(Recommendation.estimated_cost), 0)).where(
            Recommendation.business_id == bid, Recommendation.status == "pending", Recommendation.rec_type == "reorder"
        )
    ).one()
    turnover = (cogs * 365 / days) / stock_value if stock_value else None
    coverage = stock_value / (cogs / days) if cogs else None
    cur = business.base_currency if business else "LKR"
    kpis = [
        KPI(
            key="sales",
            label=f"Sales ({days}d)",
            value=round(sales_now, 2),
            unit=cur,
            change_pct=round((sales_now - sales_prev) / sales_prev * 100, 1) if sales_prev else None,
        ),
        KPI(key="stock_value", label="Stock value (at cost)", value=round(stock_value, 2), unit=cur),
        KPI(key="products", label="Active products", value=float(products)),
        KPI(
            key="turnover",
            label="Inventory turnover",
            value=round(turnover, 2) if turnover else None,
            unit="x/yr",
            hint="Annualised cost of goods sold / stock value",
        ),
        KPI(
            key="coverage",
            label="Stock coverage",
            value=round(coverage, 1) if coverage else None,
            unit="days",
            hint="Days current stock lasts at recent sales rate",
        ),
        KPI(key="stockout_risk", label="High stockout risk", value=float(risk_count), unit="items", hint="Next 7 days"),
        KPI(key="slow_stock", label="Capital in slow stock", value=round(slow_value, 2) if slow_value is not None else None, unit=cur),
        KPI(key="reorder_value", label="Pending reorders", value=round(float(pending[1]), 2), unit=cur, hint=f"{pending[0]} suggestions"),
    ]
    day = func.date(func.timezone("Asia/Colombo", Sale.transaction_date))
    trend_rows = db.execute(
        select(day, func.sum(Sale.total_value))
        .where(Sale.business_id == bid, Sale.transaction_date.between(_bounds(ref, 90)[0], e))
        .group_by(day)
        .order_by(day)
    ).all()
    sales_by_branch = dict(
        db.execute(
            select(Sale.branch_id, func.sum(Sale.total_value))
            .where(Sale.business_id == bid, Sale.transaction_date.between(s, e))
            .group_by(Sale.branch_id)
        ).all()
    )
    stock_by_branch = dict(
        db.execute(
            select(per_series.c.branch_id, func.sum(func.greatest(per_series.c.q, 0) * func.coalesce(Product.unit_cost, 0)))
            .select_from(per_series)
            .join(Product, Product.id == per_series.c.product_id)
            .group_by(per_series.c.branch_id)
        ).all()
    )
    cogs_by_branch = dict(
        db.execute(
            select(Sale.branch_id, func.sum(SaleItem.quantity * func.coalesce(Product.unit_cost, 0)))
            .join(Sale, Sale.id == SaleItem.sale_id)
            .join(Product, Product.id == SaleItem.product_id)
            .where(SaleItem.business_id == bid, Sale.transaction_date.between(s, e))
            .group_by(Sale.branch_id)
        ).all()
    )
    risks_by_branch = dict(
        db.execute(
            select(StockoutPrediction.branch_id, func.count())
            .where(
                StockoutPrediction.business_id == bid,
                StockoutPrediction.run_id == run,
                StockoutPrediction.risk_level.in_(["critical", "high"]),
            )
            .group_by(StockoutPrediction.branch_id)
        ).all()
    )
    branches = []
    for b in db.scalars(select(Branch).where(Branch.business_id == bid).order_by(Branch.code)):
        sv = float(stock_by_branch.get(b.id) or 0)
        cg = float(cogs_by_branch.get(b.id) or 0)
        branches.append(
            BranchPerformance(
                branch_id=b.id,
                branch_name=f"{b.code} · {b.name}",
                sales_value=round(float(sales_by_branch.get(b.id) or 0), 2),
                stock_value=round(sv, 2),
                stockout_risks=int(risks_by_branch.get(b.id, 0)),
                turnover=round(cg * 365 / days / sv, 2) if sv else None,
            )
        )
    cat_rows = db.execute(
        select(func.coalesce(Category.name, "Uncategorised"), func.sum(SaleItem.net_value))
        .join(Sale, Sale.id == SaleItem.sale_id)
        .join(Product, Product.id == SaleItem.product_id)
        .outerjoin(Category, Category.id == Product.category_id)
        .where(SaleItem.business_id == bid, Sale.transaction_date.between(s, e))
        .group_by(Category.name)
        .order_by(func.sum(SaleItem.net_value).desc())
    ).all()
    top_risks = [r.model_dump(mode="json") for r in stockout_risks(db, tenant, limit=6, levels=("critical", "high"))]
    last_run = db.get(ModelRun, run) if run else None
    return DashboardOut(
        period_days=days,
        currency=cur,
        as_of=ref,
        kpis=kpis,
        sales_trend=[TrendPoint(date=d, value=round(float(v or 0), 2)) for d, v in trend_rows],
        branches=branches,
        top_risks=top_risks,
        category_mix=[{"category": c, "value": round(float(v or 0), 2)} for c, v in cat_rows],
        last_model_run={
            "id": str(last_run.id),
            "completed_at": last_run.completed_at.isoformat() if last_run.completed_at else None,
            "model_version": last_run.model_version,
        }
        if last_run
        else None,
    )


def forecast_summary(
    db: Session, tenant: Tenant, branch_id: uuid.UUID | None, q: str | None, limit: int, offset: int
) -> tuple[list[ForecastSummaryRow], int]:
    bid = tenant.business_id
    run = latest_run_id(db, bid)
    agg = (
        select(
            Forecast.branch_id,
            Forecast.product_id,
            func.sum(Forecast.p50).filter(Forecast.horizon_days <= 7).label("d7"),
            func.sum(Forecast.p50).filter(Forecast.horizon_days <= 14).label("d14"),
            func.sum(Forecast.p50).label("d30"),
        )
        .where(Forecast.business_id == bid, Forecast.run_id == run, Forecast.horizon_days <= 30)
        .group_by(Forecast.branch_id, Forecast.product_id)
        .subquery()
    )
    stmt = (
        select(agg, Product.sku, Product.name, Branch.code, ForecastExplanation.drivers)
        .join(Product, Product.id == agg.c.product_id)
        .join(Branch, Branch.id == agg.c.branch_id)
        .outerjoin(
            ForecastExplanation, (ForecastExplanation.product_id == agg.c.product_id) & (ForecastExplanation.branch_id == agg.c.branch_id)
        )
    )
    if branch_id:
        stmt = stmt.where(agg.c.branch_id == branch_id)
    if q:
        like = f"%{q[:100]}%"
        stmt = stmt.where(Product.sku.ilike(like) | Product.name.ilike(like))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.execute(stmt.order_by(agg.c.d30.desc()).limit(limit).offset(offset)).all()
    out = []
    for r in rows:
        totals = next((d["totals"] for d in (r.drivers or []) if "totals" in d), {})
        t30 = totals.get("30", [float(r.d30), float(r.d30), float(r.d30)])
        out.append(
            ForecastSummaryRow(
                product_id=r.product_id,
                sku=r.sku,
                name=r.name,
                branch_id=r.branch_id,
                branch_code=r.code,
                d7=round(float(r.d7 or 0), 1),
                d14=round(float(r.d14 or 0), 1),
                d30=round(float(r.d30 or 0), 1),
                d30_p10=round(t30[1], 1),
                d30_p90=round(t30[2], 1),
            )
        )
    return out, total


def forecast_series(db: Session, tenant: Tenant, product_id: uuid.UUID, branch_id: uuid.UUID) -> ForecastSeriesOut:
    bid = tenant.business_id
    product, branch = db.get(Product, product_id), db.get(Branch, branch_id)
    if not product or product.business_id != bid or not branch or branch.business_id != bid:
        raise NotFound("Product or branch not found")
    run = latest_run_id(db, bid)
    fc = db.scalars(
        select(Forecast)
        .where(Forecast.business_id == bid, Forecast.run_id == run, Forecast.product_id == product_id, Forecast.branch_id == branch_id)
        .order_by(Forecast.forecast_date)
    ).all()
    ref = as_of_date(db, bid)
    day = func.date(func.timezone("Asia/Colombo", Sale.transaction_date))
    hist = db.execute(
        select(day, func.sum(SaleItem.quantity))
        .join(Sale, Sale.id == SaleItem.sale_id)
        .where(
            SaleItem.business_id == bid,
            SaleItem.product_id == product_id,
            Sale.branch_id == branch_id,
            SaleItem.quantity > 0,
            Sale.transaction_date >= _bounds(ref, 90)[0],
        )
        .group_by(day)
        .order_by(day)
    ).all()
    hist_map = {d: float(v) for d, v in hist}
    history = [TrendPoint(date=ref - timedelta(days=i), value=hist_map.get(ref - timedelta(days=i), 0.0)) for i in range(89, -1, -1)]
    expl = db.scalar(
        select(ForecastExplanation).where(
            ForecastExplanation.business_id == bid, ForecastExplanation.product_id == product_id, ForecastExplanation.branch_id == branch_id
        )
    )
    totals_raw = next((d["totals"] for d in (expl.drivers if expl else []) if "totals" in d), {})
    totals = {f"{k}_day": {"p50": v[0], "p10": v[1], "p90": v[2]} for k, v in totals_raw.items()}
    if not totals and fc:
        for d in (7, 14, 30):
            totals[f"{d}_day"] = {"p50": round(sum(float(f.p50) for f in fc[:d]), 1), "p10": None, "p90": None}  # type: ignore[dict-item]
    return ForecastSeriesOut(
        product_id=product_id,
        sku=product.sku,
        name=product.name,
        branch_id=branch_id,
        branch_code=branch.code,
        model_version=fc[0].model_version if fc else "none",
        history=history,
        forecast=[ForecastPoint(date=f.forecast_date, p10=float(f.p10), p50=float(f.p50), p90=float(f.p90)) for f in fc],
        totals=totals,
        explanation={"summary": expl.summary, "drivers": [d for d in expl.drivers if "feature" in d]} if expl else None,
    )


def anomalies(db: Session, tenant: Tenant, status: str | None, limit: int) -> list[AnomalyOut]:
    stmt = (
        select(Anomaly, Product.sku, Product.name, Branch.code)
        .join(Product, Product.id == Anomaly.product_id)
        .join(Branch, Branch.id == Anomaly.branch_id)
        .where(Anomaly.business_id == tenant.business_id)
    )
    if status:
        stmt = stmt.where(Anomaly.status == status)
    rows = db.execute(stmt.order_by(Anomaly.score.desc(), Anomaly.anomaly_date.desc()).limit(limit)).all()
    return [
        AnomalyOut(
            id=a.id,
            sku=s,
            product_name=n,
            branch_code=b,
            anomaly_date=a.anomaly_date,
            anomaly_type=a.anomaly_type,
            observed=a.observed,
            expected=a.expected,
            score=a.score,
            severity=a.severity,
            detection_model=a.detection_model,
            explanation=a.explanation,
            status=a.status,
        )
        for a, s, n, b in rows
    ]


def set_anomaly_status(db: Session, tenant: Tenant, anomaly_id: uuid.UUID, status: str) -> None:
    a = db.get(Anomaly, anomaly_id)
    if not a or a.business_id != tenant.business_id:
        raise NotFound("Anomaly not found")
    a.status = status


def segments(db: Session, tenant: Tenant, segment: str | None, limit: int) -> list[SegmentOut]:
    run = latest_run_id(db, tenant.business_id)
    stmt = (
        select(ProductSegment, Product.sku, Product.name)
        .join(Product, Product.id == ProductSegment.product_id)
        .where(ProductSegment.business_id == tenant.business_id, ProductSegment.run_id == run)
    )
    if segment:
        stmt = stmt.where(ProductSegment.segment == segment)
    rows = db.execute(stmt.order_by(ProductSegment.segment, Product.sku).limit(limit)).all()
    return [
        SegmentOut(product_id=s.product_id, sku=sku, name=n, segment=s.segment, features=s.features, rationale=s.rationale)
        for s, sku, n in rows
    ]


def stockout_risks(
    db: Session, tenant: Tenant, limit: int = 100, levels: tuple[str, ...] | None = None, branch_id: uuid.UUID | None = None
) -> list[StockoutRiskOut]:
    run = latest_run_id(db, tenant.business_id)
    stmt = (
        select(StockoutPrediction, Product.sku, Product.name, Branch.code)
        .join(Product, Product.id == StockoutPrediction.product_id)
        .join(Branch, Branch.id == StockoutPrediction.branch_id)
        .where(StockoutPrediction.business_id == tenant.business_id, StockoutPrediction.run_id == run)
    )
    if levels:
        stmt = stmt.where(StockoutPrediction.risk_level.in_(levels))
    if branch_id:
        stmt = stmt.where(StockoutPrediction.branch_id == branch_id)
    rows = db.execute(stmt.order_by(StockoutPrediction.probability.desc(), StockoutPrediction.available_stock).limit(limit)).all()
    return [
        StockoutRiskOut(
            product_id=p.product_id,
            sku=s,
            name=n,
            branch_id=p.branch_id,
            branch_code=b,
            probability=p.probability,
            risk_level=p.risk_level,
            days_of_cover=p.days_of_cover,
            available_stock=p.available_stock,
            horizon_days=p.horizon_days,
            model_version=p.model_version,
        )
        for p, s, n, b in rows
    ]


def recommendations(
    db: Session, tenant: Tenant, status: str | None, rec_type: str | None, limit: int, offset: int
) -> tuple[list[RecommendationOut], int]:
    src = aliased(Branch)
    stmt = (
        select(Recommendation, Product.sku, Product.name, Branch.code, src.code)
        .join(Product, Product.id == Recommendation.product_id)
        .join(Branch, Branch.id == Recommendation.branch_id)
        .outerjoin(src, src.id == Recommendation.source_branch_id)
        .where(Recommendation.business_id == tenant.business_id)
    )
    if status:
        stmt = stmt.where(Recommendation.status == status)
    if rec_type:
        stmt = stmt.where(Recommendation.rec_type == rec_type)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.execute(stmt.order_by(Recommendation.priority.desc(), Recommendation.created_at.desc()).limit(limit).offset(offset)).all()
    return [
        RecommendationOut(
            id=r.id,
            rec_type=r.rec_type,
            product_id=r.product_id,
            sku=s,
            name=n,
            branch_id=r.branch_id,
            branch_code=b,
            source_branch_code=sb,
            suggested_quantity=float(r.suggested_quantity),
            reorder_point=float(r.reorder_point) if r.reorder_point is not None else None,
            safety_stock=float(r.safety_stock) if r.safety_stock is not None else None,
            inventory_position=float(r.inventory_position) if r.inventory_position is not None else None,
            estimated_cost=float(r.estimated_cost) if r.estimated_cost is not None else None,
            order_by_date=r.order_by_date,
            priority=r.priority,
            inputs=r.inputs,
            explanation=r.explanation,
            status=r.status,
            created_at=r.created_at,
        )
        for r, s, n, b, sb in rows
    ], total
