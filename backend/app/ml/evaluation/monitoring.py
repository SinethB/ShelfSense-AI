"""Model monitoring: data drift, prediction drift and performance drift."""

from __future__ import annotations

import numpy as np
import pandas as pd


def psi(expected: np.ndarray, actual: np.ndarray, bins: int = 10) -> float:
    """Population Stability Index. <0.1 stable, 0.1-0.25 moderate shift, >0.25 significant shift."""
    expected, actual = np.asarray(expected, float), np.asarray(actual, float)
    if len(expected) < 20 or len(actual) < 20:
        return float("nan")
    edges = np.unique(np.quantile(expected, np.linspace(0, 1, bins + 1)))
    if len(edges) < 3:
        return 0.0
    e = np.histogram(np.clip(expected, edges[0], edges[-1]), edges)[0] / len(expected)
    a = np.histogram(np.clip(actual, edges[0], edges[-1]), edges)[0] / len(actual)
    e, a = np.clip(e, 1e-4, None), np.clip(a, 1e-4, None)
    return float(((a - e) * np.log(a / e)).sum())


def drift_report(panel: pd.DataFrame, forecast_daily_mean: float | None, recent_days: int = 30, reference_days: int = 90) -> dict:
    end = panel["date"].max()
    recent = panel[panel["date"] > end - pd.Timedelta(days=recent_days)]
    ref = panel[
        (panel["date"] <= end - pd.Timedelta(days=recent_days)) & (panel["date"] > end - pd.Timedelta(days=recent_days + reference_days))
    ]
    series_recent = recent.groupby(["branch_id", "product_id"])["demand"].mean()
    series_ref = ref.groupby(["branch_id", "product_id"])["demand"].mean()
    data_psi = psi(np.log1p(series_ref.to_numpy()), np.log1p(series_recent.to_numpy()))
    hist_daily = recent.groupby("date")["demand"].sum().mean() if not recent.empty else float("nan")
    out = {
        "data_drift_psi": round(data_psi, 4) if np.isfinite(data_psi) else None,
        "data_drift_status": None
        if not np.isfinite(data_psi)
        else ("stable" if data_psi < 0.1 else "moderate" if data_psi < 0.25 else "significant"),
        "recent_daily_demand": round(float(hist_daily), 2) if np.isfinite(hist_daily) else None,
    }
    if forecast_daily_mean is not None and hist_daily and np.isfinite(hist_daily):
        ratio = forecast_daily_mean / hist_daily if hist_daily > 0 else float("nan")
        out["prediction_drift_ratio"] = round(float(ratio), 3)
        out["prediction_drift_status"] = "ok" if 0.7 <= ratio <= 1.3 else "check"
    return out


def realised_error(previous: pd.DataFrame, panel: pd.DataFrame) -> dict | None:
    """Performance drift: score earlier stored forecasts against what actually sold since."""
    if previous.empty:
        return None
    actual = panel[["branch_id", "product_id", "date", "sales", "censored"]]
    m = previous.merge(actual, left_on=["branch_id", "product_id", "forecast_date"], right_on=["branch_id", "product_id", "date"])
    m = m[~m["censored"]]
    if len(m) < 50 or m["sales"].sum() <= 0:
        return None
    wape = float((m["p50"] - m["sales"]).abs().sum() / m["sales"].sum())
    return {"realised_wape": round(wape, 4), "days_scored": int(m["date"].nunique()), "points": len(m)}
