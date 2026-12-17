"""Batch intelligence pipeline: database -> ML engine -> stored, explainable outputs.

Runs outside the request path (FastAPI background task, CLI or a scheduler), so mobile
users never wait for training. Steps:

1. Extract sales, ledger movements, product master and open purchase orders.
2. Build the daily panel (censored-demand aware).
3. Forecast: rolling-origin backtest of baselines vs LightGBM, champion selection,
   final fit, 30-day P10/P50/P90 forecasts, SHAP explanations, model registry entry.
4. Stockout risk (ledger-labelled classifier, or analytical fallback).
5. Anomaly detection (seasonally adjusted residuals + ledger rules).
6. Product segmentation (HDBSCAN).
7. Replenishment optimisation and branch transfers.
8. Monitoring (data / prediction / performance drift) and notifications.
"""

from __future__ import annotations

import contextlib
import json
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import tenant_session
from app.core.logging import get_logger
from app.ml.anomaly_detection.detector import describe, detect_demand_anomalies, detect_stock_anomalies
from app.ml.data import add_inbound, build_panel, intermittency
from app.ml.evaluation.backtest import rolling_origin_backtest
from app.ml.evaluation.monitoring import drift_report, realised_error
from app.ml.forecasting.baselines import BASELINES
from app.ml.forecasting.model import FEATURE_SET_VERSION, LGBMForecaster, SeriesMatrix, explanation_text, horizon_totals
from app.ml.optimization.replenishment import SeriesInputs, apply_budget, explain, plan_series, suggest_transfers
from app.ml.segmentation.segmenter import product_features, segment_products
from app.ml.stockout.model import StockoutModel, build_features, risk_level
from app.models import (
    Anomaly,
    Branch,
    Category,
    Forecast,
    ForecastExplanation,
    InventoryEvent,
    ModelRegistry,
    ModelRun,
    Notification,
    Product,
    ProductSegment,
    PurchaseOrder,
    PurchaseOrderItem,
    Recommendation,
    Sale,
    SaleItem,
    StockoutPrediction,
    Supplier,
)

log = get_logger(__name__)
PIPELINE = "intelligence_pipeline"
LOCAL_TZ = "Asia/Colombo"


# ------------------------------------------------------------------------------------------
# Extract
# ------------------------------------------------------------------------------------------
def _local_date(col: pd.Series) -> pd.Series:
    return pd.to_datetime(col, utc=True).dt.tz_convert(LOCAL_TZ).dt.tz_localize(None).dt.normalize()


def extract(db: Session, business_id: uuid.UUID) -> dict[str, pd.DataFrame]:
    conn = db.connection()
    sales = pd.read_sql(
        select(Sale.branch_id, SaleItem.product_id, Sale.transaction_date.label("date"), SaleItem.quantity.label("qty"))
        .join(Sale, Sale.id == SaleItem.sale_id)
        .where(SaleItem.business_id == business_id, SaleItem.quantity > 0),
        conn,
    )
    moves = pd.read_sql(
        select(
            InventoryEvent.branch_id,
            InventoryEvent.product_id,
            InventoryEvent.occurred_at.label("date"),
            InventoryEvent.quantity_delta.label("delta"),
            InventoryEvent.event_type,
        ).where(InventoryEvent.business_id == business_id),
        conn,
    )
    products = pd.read_sql(
        select(
            Product.id.label("product_id"),
            Product.sku,
            Product.name,
            Product.unit,
            Category.name.label("category"),
            Product.selling_price.label("price"),
            Product.unit_cost.label("cost"),
            Product.lead_time_days,
            Product.lead_time_std_days,
            Product.minimum_order_qty.label("moq"),
            Product.pack_size,
            Supplier.default_lead_time_days.label("supplier_lead_time"),
            Supplier.lead_time_std_days.label("supplier_lead_std"),
        )
        .outerjoin(Category, Category.id == Product.category_id)
        .outerjoin(Supplier, Supplier.id == Product.primary_supplier_id)
        .where(Product.business_id == business_id, Product.is_active.is_(True)),
        conn,
    )
    inbound = pd.read_sql(
        select(
            PurchaseOrder.branch_id,
            PurchaseOrderItem.product_id,
            func.sum(PurchaseOrderItem.quantity - PurchaseOrderItem.received_quantity).label("inbound"),
        )
        .join(PurchaseOrder, PurchaseOrder.id == PurchaseOrderItem.purchase_order_id)
        .where(PurchaseOrder.business_id == business_id, PurchaseOrder.status == "confirmed")
        .group_by(PurchaseOrder.branch_id, PurchaseOrderItem.product_id),
        conn,
    )
    orders = pd.read_sql(
        select(
            PurchaseOrder.branch_id,
            PurchaseOrderItem.product_id,
            PurchaseOrder.order_date,
            PurchaseOrder.received_date,
            PurchaseOrderItem.quantity,
        )
        .join(PurchaseOrder, PurchaseOrder.id == PurchaseOrderItem.purchase_order_id)
        .where(PurchaseOrder.business_id == business_id, PurchaseOrder.status.in_(["confirmed", "received"])),
        conn,
    )
    orders["quantity"] = orders["quantity"].astype(float)
    branches = pd.read_sql(select(Branch.id.label("branch_id"), Branch.code).where(Branch.business_id == business_id), conn)
    for df in (sales, moves):
        if not df.empty:
            df["date"] = _local_date(df["date"])
    for c in ("qty",):
        sales[c] = sales[c].astype(float)
    moves["delta"] = moves["delta"].astype(float)
    for c in ("price", "cost", "moq", "pack_size", "lead_time_std_days", "supplier_lead_std"):
        products[c] = pd.to_numeric(products[c], errors="coerce").astype(float)
    inbound["inbound"] = inbound["inbound"].astype(float)
    return {"sales": sales, "moves": moves, "products": products, "inbound": inbound, "branches": branches, "orders": orders}


# ------------------------------------------------------------------------------------------
# Pipeline
# ------------------------------------------------------------------------------------------
def run_pipeline(
    business_id: uuid.UUID,
    run_id: uuid.UUID,
    *,
    user_id: uuid.UUID | None = None,
    horizon: int | None = None,
    backtest_folds: int = 3,
    budget: float | None = None,
) -> dict:
    settings = get_settings()
    horizon = horizon or settings.forecast_horizon_days
    timings: dict[str, float] = {}
    t0 = time.perf_counter()

    with tenant_session(business_id, user_id) as db:
        run = db.get(ModelRun, run_id)
        run.run_status = "running"
        run.started_at = datetime.now(UTC)

    try:
        with tenant_session(business_id, user_id) as db:
            data = extract(db, business_id)
            previous_fc = pd.read_sql(
                select(Forecast.branch_id, Forecast.product_id, Forecast.forecast_date, Forecast.p50).where(
                    Forecast.business_id == business_id,
                    Forecast.run_id.in_(
                        select(ModelRun.id)
                        .where(ModelRun.business_id == business_id, ModelRun.run_status == "succeeded", ModelRun.model_name == PIPELINE)
                        .order_by(ModelRun.completed_at.desc())
                        .limit(1)
                    ),
                ),
                db.connection(),
            )
        timings["extract"] = time.perf_counter() - t0
        result = _compute(data, previous_fc, horizon, backtest_folds, budget, settings.service_level, timings)
        t = time.perf_counter()
        with tenant_session(business_id, user_id) as db:
            _store(db, business_id, run_id, data, result, settings)
            run = db.get(ModelRun, run_id)
            run.run_status = "succeeded"
            run.completed_at = datetime.now(UTC)
            timings["store"] = time.perf_counter() - t
            run.metrics = {**result["metrics"], "timings_sec": {k: round(v, 2) for k, v in timings.items()}}
            run.model_version = result["forecast_version"]
        log.info("pipeline_succeeded", business_id=str(business_id), run_id=str(run_id), seconds=round(time.perf_counter() - t0, 1))
        return result["metrics"]
    except Exception as exc:
        log.exception("pipeline_failed", business_id=str(business_id), run_id=str(run_id))
        with tenant_session(business_id, user_id) as db:
            run = db.get(ModelRun, run_id)
            run.run_status = "failed"
            run.error = f"{type(exc).__name__}: {str(exc)[:500]}"
            run.completed_at = datetime.now(UTC)
        raise


def _compute(data: dict, previous_fc: pd.DataFrame, horizon: int, folds: int, budget: float | None, service: float, timings: dict) -> dict:
    sales, moves, products, inbound, branches = (data[k] for k in ("sales", "moves", "products", "inbound", "branches"))
    if moves.empty or sales.empty:
        raise ValueError("No sales or inventory history yet. Import data first.")
    t = time.perf_counter()
    panel = build_panel(sales[["branch_id", "product_id", "date", "qty"]], moves[["branch_id", "product_id", "date", "delta"]])
    panel = panel[panel["product_id"].isin(products["product_id"])]
    as_of = panel["date"].max()
    timings["panel"] = time.perf_counter() - t

    # ---------------- forecasting ----------------
    t = time.perf_counter()
    cat_codes = {c: i for i, c in enumerate(sorted(products["category"].fillna("Uncategorised").unique()))}
    br_codes = {b: i for i, b in enumerate(branches["branch_id"])}
    static = (
        panel[["branch_id", "product_id"]]
        .drop_duplicates()
        .merge(products[["product_id", "category", "price"]], on="product_id", how="left")
    )
    static["branch_code"] = static["branch_id"].map(br_codes)
    static["category_code"] = static["category"].fillna("Uncategorised").map(cat_codes)
    m = SeriesMatrix.from_panel(panel, static[["branch_id", "product_id", "branch_code", "category_code", "price"]])
    n_days = m.demand.shape[1]
    metrics: dict = {"as_of": str(as_of.date()), "series": int(m.demand.shape[0]), "history_days": int(n_days)}

    use_lgbm = n_days >= 150
    bt = None
    if n_days >= 150:
        bt = rolling_origin_backtest(m, horizon=min(28, horizon), folds=folds)
        metrics["forecast_backtest"] = bt.to_dict()
        use_lgbm = bt.champion == "lightgbm"
    hist = np.nan_to_num(m.demand)
    if use_lgbm:
        model = LGBMForecaster().fit(m)
        fc = model.predict(m, horizon)
        drivers = model.explain_first_step()
        metrics["feature_importance"] = dict(list(model.feature_importance.items())[:10])
        algo = "lightgbm-global-quantile"
    else:
        model = None
        name = bt.best_baseline if bt else "moving_average"
        mean = BASELINES[name](hist, horizon)
        resid = hist[:, -56:] - BASELINES[name](hist[:, :-56], 56) if n_days > 120 else np.zeros((hist.shape[0], 1))
        lo_q, hi_q = np.quantile(resid, 0.1, axis=1, keepdims=True), np.quantile(resid, 0.9, axis=1, keepdims=True)
        fc = {"mean": mean, "p10": np.clip(mean + lo_q, 0, None), "p90": np.maximum(mean + hi_q, mean)}
        drivers = []
        algo = f"baseline-{name}"
    version = f"{algo}-{FEATURE_SET_VERSION}-{datetime.now(UTC):%Y%m%d%H%M}"
    timings["forecast"] = time.perf_counter() - t

    # ---------------- stockout risk ----------------
    t = time.perf_counter()
    lead = products.set_index("product_id")["lead_time_days"].fillna(products.set_index("product_id")["supplier_lead_time"]).fillna(14)
    feats = build_features(add_inbound(panel, data["orders"]), lead, horizon=7)
    so_model = StockoutModel(horizon=7).fit(feats)
    current = feats[feats["date"] == as_of].copy()
    current["probability"] = so_model.predict_proba(current)
    metrics["stockout_model"] = so_model.metrics
    timings["stockout"] = time.perf_counter() - t

    # ---------------- anomalies ----------------
    t = time.perf_counter()
    adjustments = moves[moves["event_type"].isin(["adjustment", "correction"])][["branch_id", "product_id", "date", "delta"]]
    anomalies = pd.concat(
        [detect_demand_anomalies(panel), detect_stock_anomalies(adjustments[adjustments["date"] > as_of - pd.Timedelta(days=60)], panel)],
        ignore_index=True,
    )
    metrics["anomalies"] = len(anomalies)
    timings["anomalies"] = time.perf_counter() - t

    # ---------------- segmentation ----------------
    t = time.perf_counter()
    pf = product_features(panel, products.rename(columns={}))
    segments, seg_meta = segment_products(pf) if len(pf) >= 4 else (pd.DataFrame(), {})
    metrics["segmentation"] = seg_meta
    timings["segmentation"] = time.perf_counter() - t

    # ---------------- replenishment ----------------
    t = time.perf_counter()
    rng = np.random.default_rng(42)
    keys = m.keys
    prod_idx = products.set_index("product_id")
    inbound_map = {(r.branch_id, r.product_id): r.inbound for r in inbound.itertuples()}
    stock_now = panel[panel["date"] == as_of].set_index(["branch_id", "product_id"])["stock_eod"]
    prob_map = current.set_index(["branch_id", "product_id"])["probability"].to_dict()
    plans = []
    lead_mean = fc["mean"]
    for i, k in enumerate(keys.itertuples(index=False)):
        pr = prod_idx.loc[k.product_id]
        L = float(
            pr["lead_time_days"]
            if pd.notna(pr["lead_time_days"])
            else (pr["supplier_lead_time"] if pd.notna(pr["supplier_lead_time"]) else 14)
        )
        sL = float(
            pr["lead_time_std_days"]
            if pd.notna(pr["lead_time_std_days"])
            else (pr["supplier_lead_std"] if pd.notna(pr["supplier_lead_std"]) else L * 0.2)
        )
        h90 = hist[i, -90:]
        adi, _ = intermittency(h90)
        mu_d = float(lead_mean[i, : max(int(L), 7)].mean())
        plans.append(
            plan_series(
                SeriesInputs(
                    branch_id=k.branch_id,
                    product_id=k.product_id,
                    sku=pr["sku"],
                    on_hand=float(max(stock_now.get((k.branch_id, k.product_id), 0.0), 0.0)),
                    inbound=float(inbound_map.get((k.branch_id, k.product_id), 0.0)),
                    mu_d=mu_d,
                    sigma_d=float(h90.std()),
                    lead_time=L,
                    sigma_lead_time=sL,
                    unit_cost=float(pr["cost"] or 0),
                    moq=float(pr["moq"] or 0),
                    pack_size=float(pr["pack_size"] or 0),
                    adi=adi,
                    history=hist[i, -180:],
                    stockout_probability=float(prob_map.get((k.branch_id, k.product_id), 0.0)),
                ),
                service_level=service,
                coverage_days=14,
                review_days=7,
                rng=rng,
            )
        )
    transfers = suggest_transfers(plans)
    plans = apply_budget(plans, budget)
    to_order = [p for p in plans if p.needs_order and p.order_quantity > 0]
    metrics["replenishment"] = {
        "reorders": len(to_order),
        "transfers": len(transfers),
        "service_level": service,
        "working_capital_required": round(float(sum(p.estimated_cost for p in to_order)), 2),
        "intermittent_series": int(sum(p.method == "bootstrap_intermittent" for p in plans)),
    }
    timings["replenishment"] = time.perf_counter() - t

    # ---------------- monitoring ----------------
    metrics["monitoring"] = drift_report(panel, float(fc["mean"][:, :7].sum(axis=0).mean()))
    if not previous_fc.empty:
        previous_fc = previous_fc.assign(forecast_date=pd.to_datetime(previous_fc["forecast_date"]), p50=previous_fc["p50"].astype(float))
        perf = realised_error(previous_fc, panel)
        if perf:
            metrics["monitoring"]["performance"] = perf

    return {
        "panel": panel,
        "keys": keys,
        "fc": fc,
        "drivers": drivers,
        "forecast_version": version,
        "algo": algo,
        "interval_scale": bt.total_interval_scale if (bt and use_lgbm) else 1.0,
        "model": model,
        "current_risk": current,
        "stockout_version": so_model.version,
        "anomalies": anomalies,
        "segments": segments,
        "plans": plans,
        "transfers": transfers,
        "metrics": metrics,
        "as_of": as_of,
        "training_start": panel["date"].min(),
    }


# ------------------------------------------------------------------------------------------
# Store
# ------------------------------------------------------------------------------------------
def _store(db: Session, bid: uuid.UUID, run_id: uuid.UUID, data: dict, r: dict, settings) -> None:
    products = data["products"].set_index("product_id")
    branch_code = data["branches"].set_index("branch_id")["code"].to_dict()
    as_of = r["as_of"]
    keys, fc = r["keys"], r["fc"]
    horizon = fc["mean"].shape[1]
    now = datetime.now(UTC)

    # Retention: keep 90 days of forecast history (used for performance-drift monitoring).
    db.execute(delete(Forecast).where(Forecast.business_id == bid, Forecast.created_at < now - timedelta(days=90)))
    rows = []
    for i, k in enumerate(keys.itertuples(index=False)):
        for h in range(horizon):
            rows.append(
                {
                    "business_id": bid,
                    "branch_id": k.branch_id,
                    "product_id": k.product_id,
                    "forecast_date": (as_of + pd.Timedelta(days=h + 1)).date(),
                    "horizon_days": h + 1,
                    "p10": round(float(fc["p10"][i, h]), 3),
                    "p50": round(float(fc["mean"][i, h]), 3),
                    "p90": round(float(fc["p90"][i, h]), 3),
                    "model_version": r["forecast_version"],
                    "run_id": run_id,
                }
            )
    for chunk in range(0, len(rows), 5000):
        db.execute(insert(Forecast), rows[chunk : chunk + 5000])

    db.execute(delete(ForecastExplanation).where(ForecastExplanation.business_id == bid))
    if r["drivers"]:
        tot = {d: horizon_totals(fc["mean"], fc["p10"], fc["p90"], d, r["interval_scale"]) for d in (7, 14, 30) if d <= horizon}
        expl = []
        for i, k in enumerate(keys.itertuples(index=False)):
            sku = products.at[k.product_id, "sku"]
            drivers = r["drivers"][i]
            expl.append(
                {
                    "business_id": bid,
                    "branch_id": k.branch_id,
                    "product_id": k.product_id,
                    "run_id": run_id,
                    "drivers": [
                        *drivers,
                        {
                            "totals": {
                                str(d): [round(float(v[0][i]), 2), round(float(v[1][i]), 2), round(float(v[2][i]), 2)]
                                for d, v in tot.items()
                            }
                        },
                    ],
                    "summary": explanation_text(drivers, sku),
                }
            )
        db.execute(insert(ForecastExplanation), expl)

    # Stockout predictions
    cur = r["current_risk"]
    db.execute(
        insert(StockoutPrediction),
        [
            {
                "business_id": bid,
                "branch_id": row.branch_id,
                "product_id": row.product_id,
                "horizon_days": 7,
                "probability": round(float(row.probability), 4),
                "risk_level": risk_level(float(row.probability), float(row.stock_eod)),
                "days_of_cover": None if row.days_of_cover >= 365 else round(float(row.days_of_cover), 1),
                "available_stock": round(float(row.stock_eod), 3),
                "features": {
                    "avg_daily_demand_28d": round(float(row.rmean_28 or 0), 3),
                    "lead_time_days": float(row.lead_time),
                    "stockouts_last_90d": int(row.stockouts_90),
                },
                "model_version": r["stockout_version"],
                "run_id": run_id,
            }
            for row in cur.itertuples()
        ]
        or [],
    )

    # Anomalies: refresh open ones, keep anything a user already reviewed.
    reviewed = {
        (a.branch_id, a.product_id, a.anomaly_date, a.anomaly_type)
        for a in db.execute(
            select(Anomaly.branch_id, Anomaly.product_id, Anomaly.anomaly_date, Anomaly.anomaly_type).where(
                Anomaly.business_id == bid, Anomaly.status != "open"
            )
        ).all()
    }
    db.execute(delete(Anomaly).where(Anomaly.business_id == bid, Anomaly.status == "open"))
    an_rows = []
    for _, a in r["anomalies"].iterrows():
        key = (a["branch_id"], a["product_id"], pd.Timestamp(a["date"]).date(), a["anomaly_type"])
        if key in reviewed or a["product_id"] not in products.index:
            continue
        an_rows.append(
            {
                "business_id": bid,
                "branch_id": a["branch_id"],
                "product_id": a["product_id"],
                "anomaly_date": key[2],
                "anomaly_type": a["anomaly_type"],
                "observed": round(float(a["sales"]), 3),
                "expected": round(float(a["expected"]), 3),
                "score": round(float(a["score"]), 3),
                "severity": a["severity"],
                "detection_model": a["detection_model"],
                "explanation": describe(a, products.at[a["product_id"], "sku"], branch_code.get(a["branch_id"], "?")),
                "status": "open",
                "run_id": run_id,
            }
        )
    if an_rows:
        db.execute(insert(Anomaly), an_rows)

    # Segments
    seg = r["segments"]
    if not seg.empty:
        feature_cols = ["frequency", "adi", "cv2", "avg_daily_demand", "turnover", "days_since_last_sale", "seasonality", "revenue_share"]
        db.execute(
            insert(ProductSegment),
            [
                {
                    "business_id": bid,
                    "product_id": s.product_id,
                    "segment": s.segment,
                    "cluster_label": int(s.cluster_label),
                    "features": {c: round(float(getattr(s, c)), 4) for c in feature_cols},
                    "rationale": s.rationale,
                    "run_id": run_id,
                }
                for s in seg.itertuples()
            ],
        )

    # Recommendations: supersede pending ones from older runs.
    db.execute(
        update(Recommendation).where(Recommendation.business_id == bid, Recommendation.status == "pending").values(status="superseded")
    )
    rec_rows = []
    for p in r["plans"]:
        if not (p.needs_order and p.order_quantity > 0):
            continue
        unit = products.at[p.product_id, "unit"]
        rec_rows.append(
            {
                "business_id": bid,
                "branch_id": p.branch_id,
                "product_id": p.product_id,
                "rec_type": "reorder",
                "suggested_quantity": p.order_quantity,
                "reorder_point": round(p.reorder_point, 3),
                "safety_stock": round(p.safety_stock, 3),
                "inventory_position": round(p.inventory_position, 3),
                "estimated_cost": round(p.estimated_cost, 2),
                "order_by_date": (as_of + pd.Timedelta(days=max(0, int(p.days_until_reorder)))).date(),
                "priority": p.priority,
                "inputs": p.inputs(),
                "explanation": explain(p, unit),
                "status": "pending",
                "run_id": run_id,
            }
        )
    for tr in r["transfers"]:
        unit = products.at[tr.product_id, "unit"]
        rec_rows.append(
            {
                "business_id": bid,
                "branch_id": tr.to_branch,
                "product_id": tr.product_id,
                "source_branch_id": tr.from_branch,
                "rec_type": "transfer",
                "suggested_quantity": tr.quantity,
                "estimated_cost": 0,
                "priority": 1.0,
                "order_by_date": as_of.date() + timedelta(days=1),
                "inputs": {"donor_surplus": tr.donor_surplus, "receiver_gap": tr.receiver_gap},
                "explanation": (
                    f"{branch_code[tr.from_branch]} holds about {tr.donor_surplus:g} {unit} more than it needs, while "
                    f"{branch_code[tr.to_branch]} is {tr.receiver_gap:g} {unit} short of its reorder point plus 14 days of cover. "
                    f"Transferring {tr.quantity:g} {unit} avoids a purchase and the supplier lead time."
                ),
                "status": "pending",
                "run_id": run_id,
            }
        )
    if rec_rows:
        db.execute(insert(Recommendation), rec_rows)

    # Model registry + artifact
    artifact_uri = None
    if r["model"] is not None:
        out_dir = Path(settings.model_artifact_dir) / str(bid) / r["forecast_version"]
        try:
            out_dir.mkdir(parents=True, exist_ok=True)
            for name, booster in r["model"].models.items():
                booster.save_model(str(out_dir / f"{name}.txt"))
            (out_dir / "metadata.json").write_text(
                json.dumps(
                    {"feature_set": FEATURE_SET_VERSION, "metrics": r["metrics"].get("forecast_backtest", {}).get("summary")}, default=str
                )
            )
            artifact_uri = str(out_dir)
        except OSError:
            log.warning("artifact_save_failed", path=str(out_dir))
    db.execute(
        update(ModelRegistry)
        .where(
            ModelRegistry.business_id == bid, ModelRegistry.model_name == "demand_forecast", ModelRegistry.deployment_status == "deployed"
        )
        .values(deployment_status="retired")
    )
    db.add(
        ModelRegistry(
            business_id=bid,
            model_name="demand_forecast",
            model_version=r["forecast_version"],
            algorithm=r["algo"],
            training_period_start=r["training_start"].date(),
            training_period_end=as_of.date(),
            feature_set_version=FEATURE_SET_VERSION,
            metrics=r["metrics"].get("forecast_backtest", {}).get("summary"),
            artifact_uri=artifact_uri,
            deployment_status="deployed",
            approval_status="auto",
        )
    )
    db.add(
        ModelRegistry(
            business_id=bid,
            model_name="stockout_risk",
            model_version=r["stockout_version"],
            algorithm=r["stockout_version"].split("-")[1],
            training_period_start=r["training_start"].date(),
            training_period_end=as_of.date(),
            feature_set_version="so-1.0",
            metrics=r["metrics"].get("stockout_model"),
            deployment_status="deployed",
            approval_status="auto",
        )
    )

    _notify(db, bid, r, products, branch_code)


def _notify(db: Session, bid: uuid.UUID, r: dict, products: pd.DataFrame, branch_code: dict) -> None:
    cur = r["current_risk"]
    critical = cur[(cur["probability"] >= 0.6) | (cur["stock_eod"] <= 0)].sort_values("probability", ascending=False)
    notes = []
    if len(critical):
        top = ", ".join(
            f"{products.at[p, 'sku']} @ {branch_code.get(b, '?')}"
            for b, p in critical[["branch_id", "product_id"]].head(5).itertuples(index=False)
        )
        notes.append(
            (
                "stockout",
                "critical" if (critical["stock_eod"] <= 0).any() else "high",
                f"{len(critical)} products at high risk of stockout",
                f"Within 7 days: {top}{' and more' if len(critical) > 5 else ''}. Review replenishment suggestions.",
            )
        )
    an = r["anomalies"]
    if len(an):
        high = an[an["severity"] == "high"]
        if len(high):
            notes.append(
                (
                    "anomaly",
                    "high",
                    f"{len(high)} unusual sales or stock events detected",
                    "Open Intelligence > Anomalies to review spikes, demand collapses and unexplained stock losses.",
                )
            )
    recs = [p for p in r["plans"] if p.needs_order]
    if recs:
        notes.append(
            (
                "replenishment",
                "info",
                f"{len(recs)} replenishment suggestions ready",
                f"Estimated working capital: {sum(p.estimated_cost for p in recs):,.0f}. Approve or dismiss each suggestion.",
            )
        )
    for kind, sev, title, body in notes:
        db.add(Notification(business_id=bid, kind=kind, severity=sev, title=title, body=body))


def queue_run(db: Session, business_id: uuid.UUID, user_id: uuid.UUID | None) -> ModelRun:
    run = ModelRun(business_id=business_id, model_name=PIPELINE, model_version="pending", run_status="queued", triggered_by=user_id)
    db.add(run)
    db.flush()
    return run


def run_in_background(business_id: uuid.UUID, run_id: uuid.UUID, user_id: uuid.UUID | None, budget: float | None = None) -> None:
    # Failures are already recorded on the ModelRun (status=failed, error) and logged.
    with contextlib.suppress(Exception):
        run_pipeline(business_id, run_id, user_id=user_id, budget=budget)


if __name__ == "__main__":  # python -m app.workers.prediction_jobs <business_id>
    import sys

    from app.core.logging import configure_logging

    configure_logging()
    bid = uuid.UUID(sys.argv[1])
    with tenant_session(bid) as s:
        rid = queue_run(s, bid, None).id
    print(json.dumps(run_pipeline(bid, rid), indent=2, default=str))
