"""Approved analytical tools for the AI business advisor.

Every figure the assistant states comes from one of these functions (SQL over the tenant's
data and stored model outputs). The language model only *explains* this evidence; it is
never allowed to invent sales figures, stock values, forecasts or probabilities.

Tools never return customer identifiers, so no personal data reaches an external LLM.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import Float, cast, func, select
from sqlalchemy.orm import Session

from app.models import (
    Anomaly,
    Branch,
    Category,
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
from app.services.inventory import as_of_date


@dataclass
class Evidence:
    tool: str
    title: str
    period: str
    scope: str
    figures: dict[str, Any] = field(default_factory=dict)
    rows: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "tool": self.tool,
            "title": self.title,
            "period": self.period,
            "scope": self.scope,
            "figures": self.figures,
            "rows": self.rows,
        }


def _latest_run(db: Session, bid: uuid.UUID) -> uuid.UUID | None:
    return db.scalar(
        select(ModelRun.id)
        .where(ModelRun.business_id == bid, ModelRun.run_status == "succeeded")
        .order_by(ModelRun.completed_at.desc())
        .limit(1)
    )


def _day_bounds(ref, days: int, offset: int = 0) -> tuple[datetime, datetime]:
    end = datetime.combine(ref - timedelta(days=offset), datetime.max.time(), UTC)
    start = datetime.combine(ref - timedelta(days=offset + days - 1), datetime.min.time(), UTC)
    return start, end


def sales_summary(db: Session, bid: uuid.UUID, days: int = 30) -> Evidence:
    ref = as_of_date(db, bid)

    def total(offset: int) -> tuple[float, int]:
        s, e = _day_bounds(ref, days, offset)
        row = db.execute(
            select(func.coalesce(func.sum(Sale.total_value), 0), func.count(Sale.id)).where(
                Sale.business_id == bid, Sale.transaction_date.between(s, e)
            )
        ).one()
        return float(row[0]), int(row[1])

    cur, n = total(0)
    prev, _ = total(days)
    s, e = _day_bounds(ref, days)
    cats = db.execute(
        select(func.coalesce(Category.name, "Uncategorised"), func.sum(SaleItem.net_value).label("v"))
        .join(Sale, Sale.id == SaleItem.sale_id)
        .join(Product, Product.id == SaleItem.product_id)
        .outerjoin(Category, Category.id == Product.category_id)
        .where(SaleItem.business_id == bid, Sale.transaction_date.between(s, e))
        .group_by(Category.name)
        .order_by(func.sum(SaleItem.net_value).desc())
        .limit(5)
    ).all()
    change = round((cur - prev) / prev * 100, 1) if prev else None
    return Evidence(
        "sales_summary",
        "Sales performance",
        f"last {days} days to {ref}",
        "all branches",
        {"sales_value": round(cur, 2), "previous_period_sales": round(prev, 2), "change_pct": change, "invoices": n},
        [{"category": c, "sales_value": round(float(v or 0), 2)} for c, v in cats],
    )


def inventory_value_change(db: Session, bid: uuid.UUID, days: int = 30) -> Evidence:
    ref = as_of_date(db, bid)
    end_now = datetime.combine(ref, datetime.max.time(), UTC)
    end_prev = end_now - timedelta(days=days)
    value = func.sum(InventoryEvent.quantity_delta * func.coalesce(Product.unit_cost, 0))

    def stock_value(until: datetime) -> float:
        return float(
            db.scalar(
                select(value)
                .join(Product, Product.id == InventoryEvent.product_id)
                .where(InventoryEvent.business_id == bid, InventoryEvent.occurred_at <= until)
            )
            or 0
        )

    now_v, prev_v = stock_value(end_now), stock_value(end_prev)
    by_type = db.execute(
        select(InventoryEvent.event_type, value)
        .join(Product, Product.id == InventoryEvent.product_id)
        .where(InventoryEvent.business_id == bid, InventoryEvent.occurred_at > end_prev, InventoryEvent.occurred_at <= end_now)
        .group_by(InventoryEvent.event_type)
    ).all()
    by_cat = db.execute(
        select(func.coalesce(Category.name, "Uncategorised"), value)
        .join(Product, Product.id == InventoryEvent.product_id)
        .outerjoin(Category, Category.id == Product.category_id)
        .where(InventoryEvent.business_id == bid, InventoryEvent.occurred_at > end_prev, InventoryEvent.occurred_at <= end_now)
        .group_by(Category.name)
        .order_by(value.desc())
        .limit(3)
    ).all()
    slow = (
        db.scalar(
            select(func.count())
            .select_from(ProductSegment)
            .where(
                ProductSegment.business_id == bid,
                ProductSegment.run_id == _latest_run(db, bid),
                ProductSegment.segment.in_(["Slow movers", "Dormant products"]),
            )
        )
        or 0
    )
    change = round((now_v - prev_v) / prev_v * 100, 1) if prev_v else None
    return Evidence(
        "inventory_value_change",
        "Inventory value change",
        f"{end_prev.date()} to {ref}",
        "all branches",
        {
            "stock_value_now": round(now_v, 2),
            "stock_value_before": round(prev_v, 2),
            "change_pct": change,
            "slow_or_dormant_skus": int(slow),
        },
        [{"movement": t, "value": round(float(v or 0), 2)} for t, v in by_type]
        + [{"category": c, "net_value_added": round(float(v or 0), 2)} for c, v in by_cat],
    )


def stockout_risks(db: Session, bid: uuid.UUID, limit: int = 8) -> Evidence:
    run = _latest_run(db, bid)
    rows = db.execute(
        select(
            Product.sku,
            Product.name,
            Branch.code,
            StockoutPrediction.probability,
            StockoutPrediction.days_of_cover,
            StockoutPrediction.available_stock,
            StockoutPrediction.risk_level,
        )
        .join(Product, Product.id == StockoutPrediction.product_id)
        .join(Branch, Branch.id == StockoutPrediction.branch_id)
        .where(
            StockoutPrediction.business_id == bid, StockoutPrediction.run_id == run, StockoutPrediction.risk_level.in_(["critical", "high"])
        )
        .order_by(StockoutPrediction.probability.desc(), StockoutPrediction.available_stock)
        .limit(limit)
    ).all()
    counts = dict(
        db.execute(
            select(StockoutPrediction.risk_level, func.count())
            .where(StockoutPrediction.business_id == bid, StockoutPrediction.run_id == run)
            .group_by(StockoutPrediction.risk_level)
        ).all()
    )
    return Evidence(
        "stockout_risks",
        "Products likely to run out",
        "next 7 days",
        "all branches",
        {"critical": counts.get("critical", 0), "high": counts.get("high", 0), "medium": counts.get("medium", 0)},
        [
            {"sku": s, "name": n, "branch": b, "probability": round(p, 2), "days_of_cover": d, "stock": a, "risk": r}
            for s, n, b, p, d, a, r in rows
        ],
    )


def reorder_suggestions(db: Session, bid: uuid.UUID, limit: int = 8) -> Evidence:
    q = (
        select(
            Product.sku,
            Product.name,
            Branch.code,
            Recommendation.rec_type,
            Recommendation.suggested_quantity,
            Recommendation.estimated_cost,
            Recommendation.order_by_date,
            Product.unit,
        )
        .join(Product, Product.id == Recommendation.product_id)
        .join(Branch, Branch.id == Recommendation.branch_id)
        .where(Recommendation.business_id == bid, Recommendation.status == "pending")
    )
    rows = db.execute(q.order_by(Recommendation.priority.desc()).limit(limit)).all()
    agg = db.execute(
        select(func.count(), func.coalesce(func.sum(Recommendation.estimated_cost), 0)).where(
            Recommendation.business_id == bid, Recommendation.status == "pending", Recommendation.rec_type == "reorder"
        )
    ).one()
    transfers = (
        db.scalar(
            select(func.count())
            .select_from(Recommendation)
            .where(Recommendation.business_id == bid, Recommendation.status == "pending", Recommendation.rec_type == "transfer")
        )
        or 0
    )
    return Evidence(
        "reorder_suggestions",
        "What to reorder",
        "current recommendations",
        "all branches",
        {"reorder_count": int(agg[0]), "working_capital_required": round(float(agg[1]), 2), "transfer_count": int(transfers)},
        [
            {
                "sku": s,
                "name": n,
                "branch": b,
                "type": t,
                "quantity": float(qv),
                "unit": u,
                "estimated_cost": float(c or 0),
                "order_by": str(d) if d else None,
            }
            for s, n, b, t, qv, c, d, u in rows
        ],
    )


def slow_movers(db: Session, bid: uuid.UUID, limit: int = 8) -> Evidence:
    run = _latest_run(db, bid)
    stock = (
        select(InventoryEvent.product_id, func.sum(InventoryEvent.quantity_delta).label("qty"))
        .where(InventoryEvent.business_id == bid)
        .group_by(InventoryEvent.product_id)
        .subquery()
    )
    tied = func.greatest(stock.c.qty, 0) * func.coalesce(Product.unit_cost, 0)
    rows = db.execute(
        select(
            Product.sku,
            Product.name,
            ProductSegment.segment,
            tied.label("value"),
            cast(ProductSegment.features["days_since_last_sale"].astext, Float),
        )
        .join(Product, Product.id == ProductSegment.product_id)
        .join(stock, stock.c.product_id == Product.id)
        .where(
            ProductSegment.business_id == bid, ProductSegment.run_id == run, ProductSegment.segment.in_(["Slow movers", "Dormant products"])
        )
        .order_by(tied.desc())
        .limit(limit)
    ).all()
    total = (
        db.scalar(
            select(func.sum(tied))
            .select_from(ProductSegment)
            .join(Product, Product.id == ProductSegment.product_id)
            .join(stock, stock.c.product_id == Product.id)
            .where(
                ProductSegment.business_id == bid,
                ProductSegment.run_id == run,
                ProductSegment.segment.in_(["Slow movers", "Dormant products"]),
            )
        )
        or 0
    )
    return Evidence(
        "slow_movers",
        "Working capital tied up in slow stock",
        "current stock",
        "all branches",
        {"capital_in_slow_stock": round(float(total), 2), "products_listed": len(rows)},
        [{"sku": s, "name": n, "segment": g, "stock_value": round(float(v or 0), 2), "days_since_last_sale": d} for s, n, g, v, d in rows],
    )


def unusual_demand(db: Session, bid: uuid.UUID, limit: int = 6) -> Evidence:
    rows = db.execute(
        select(
            Product.sku,
            Branch.code,
            Anomaly.anomaly_date,
            Anomaly.anomaly_type,
            Anomaly.observed,
            Anomaly.expected,
            Anomaly.severity,
            Anomaly.explanation,
        )
        .join(Product, Product.id == Anomaly.product_id)
        .join(Branch, Branch.id == Anomaly.branch_id)
        .where(Anomaly.business_id == bid, Anomaly.status == "open")
        .order_by(Anomaly.score.desc())
        .limit(limit)
    ).all()
    total = db.scalar(select(func.count()).select_from(Anomaly).where(Anomaly.business_id == bid, Anomaly.status == "open")) or 0
    return Evidence(
        "unusual_demand",
        "Unusual demand and stock events",
        "last 60 days",
        "all branches",
        {"open_anomalies": int(total)},
        [
            {"sku": s, "branch": b, "date": str(d), "type": t, "observed": o, "expected": round(e, 1), "severity": v, "detail": x}
            for s, b, d, t, o, e, v, x in rows
        ],
    )


def branch_comparison(db: Session, bid: uuid.UUID, days: int = 30) -> Evidence:
    ref = as_of_date(db, bid)
    s, e = _day_bounds(ref, days)
    stock = (
        select(InventoryEvent.branch_id, func.sum(InventoryEvent.quantity_delta * func.coalesce(Product.unit_cost, 0)).label("v"))
        .join(Product, Product.id == InventoryEvent.product_id)
        .where(InventoryEvent.business_id == bid)
        .group_by(InventoryEvent.branch_id)
        .subquery()
    )
    sales = (
        select(Sale.branch_id, func.sum(Sale.total_value).label("v"))
        .where(Sale.business_id == bid, Sale.transaction_date.between(s, e))
        .group_by(Sale.branch_id)
        .subquery()
    )
    rows = db.execute(
        select(Branch.code, Branch.name, func.coalesce(sales.c.v, 0), func.coalesce(stock.c.v, 0))
        .outerjoin(sales, sales.c.branch_id == Branch.id)
        .outerjoin(stock, stock.c.branch_id == Branch.id)
        .where(Branch.business_id == bid)
        .order_by(Branch.code)
    ).all()
    return Evidence(
        "branch_comparison",
        "Branch performance",
        f"last {days} days to {ref}",
        "per branch",
        {"branches": len(rows)},
        [
            {
                "branch": c,
                "name": n,
                "sales_value": round(float(sv), 2),
                "stock_value": round(float(st), 2),
                "stock_to_monthly_sales": round(float(st) / float(sv), 2) if sv else None,
            }
            for c, n, sv, st in rows
        ],
    )


def explain_forecast(db: Session, bid: uuid.UUID, sku: str) -> Evidence:
    rows = db.execute(
        select(Product.sku, Product.name, Branch.code, ForecastExplanation.summary, ForecastExplanation.drivers)
        .join(Product, Product.id == ForecastExplanation.product_id)
        .join(Branch, Branch.id == ForecastExplanation.branch_id)
        .where(ForecastExplanation.business_id == bid, Product.sku == sku.upper())
    ).all()
    out = []
    for s, n, b, summary, drivers in rows:
        totals = next((d["totals"] for d in drivers if "totals" in d), {})
        out.append(
            {"sku": s, "name": n, "branch": b, "explanation": summary, "next_7_days": totals.get("7"), "next_30_days": totals.get("30")}
        )
    return Evidence(
        "explain_forecast", f"Forecast for {sku.upper()}", "next 30 days", "per branch", {"branches_with_forecast": len(out)}, out
    )


def segment_overview(db: Session, bid: uuid.UUID) -> Evidence:
    run = _latest_run(db, bid)
    rows = db.execute(
        select(ProductSegment.segment, func.count())
        .where(ProductSegment.business_id == bid, ProductSegment.run_id == run)
        .group_by(ProductSegment.segment)
        .order_by(func.count().desc())
    ).all()
    return Evidence("segment_overview", "Product segments", "last 12 months", "all products", {seg: int(c) for seg, c in rows}, [])


def weekly_summary(db: Session, bid: uuid.UUID) -> list[Evidence]:
    return [sales_summary(db, bid, 7), stockout_risks(db, bid, 5), reorder_suggestions(db, bid, 5), unusual_demand(db, bid, 3)]


def find_sku(db: Session, bid: uuid.UUID, text: str) -> str | None:
    import re

    for token in re.findall(r"[A-Za-z]{2,4}-\d{2,6}|[A-Za-z0-9]+-[A-Za-z0-9-]+", text):
        if db.scalar(select(Product.id).where(Product.business_id == bid, Product.sku == token.upper())):
            return token.upper()
    return None
