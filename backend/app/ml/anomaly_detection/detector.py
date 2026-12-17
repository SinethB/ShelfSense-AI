"""Inventory & demand anomaly detection.

Detection runs on *seasonally adjusted residuals*: each day's sales are compared with an
expectation built from the series' recent level and its own day-of-week profile, so normal
weekly peaks (e.g. busy Saturdays) are not flagged.

Two detectors vote: a robust statistical detector (median/MAD z-score) and an Isolation
Forest over residual features. Local Outlier Factor is available as a benchmark
(see ``benchmark``). Ledger checks catch stock that disappears without matching sales.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.neighbors import LocalOutlierFactor

ROBUST_Z_THRESHOLD = 3.5
SPIKE_HI_RATIO = 2.2  # sales must exceed 2.2x the series' own 99th-percentile day (tuned on labelled Dataset A)


def seasonal_residuals(panel: pd.DataFrame, level_window: int = 28) -> pd.DataFrame:
    df = panel.sort_values(["branch_id", "product_id", "date"]).copy()
    g = df.groupby(["branch_id", "product_id"], sort=False)
    level = g["demand"].transform(lambda s: s.shift(1).rolling(level_window, min_periods=14).mean())
    df["dow"] = df["date"].dt.dayofweek
    # Day-of-week multiplicative profile per series (trailing 16 weeks, excluding the current day).
    dow_mean = df.groupby(["branch_id", "product_id", "dow"], sort=False)["demand"].transform(
        lambda s: s.shift(1).rolling(16, min_periods=4).mean()
    )
    series_mean = g["demand"].transform(lambda s: s.shift(1).rolling(112, min_periods=28).mean())
    factor = (dow_mean / series_mean).where(series_mean > 0).clip(0.3, 3.0).fillna(1.0)
    df["expected"] = (level * factor).fillna(level)
    df["residual"] = df["sales"] - df["expected"]
    med = g["residual"].transform(lambda s: s.shift(1).rolling(90, min_periods=28).median())
    df["_dev"] = (df["residual"] - med).abs()
    mad = df.groupby(["branch_id", "product_id"], sort=False)["_dev"].transform(lambda s: s.shift(1).rolling(90, min_periods=28).median())
    scale = (1.4826 * mad).clip(lower=0.5)
    df["robust_z"] = (df["residual"] - med) / scale
    df["log_ratio"] = np.log1p(df["sales"]) - np.log1p(df["expected"].clip(lower=0))
    # Lumpy demand (e.g. one 25 sqm tile order) makes daily averages a poor yardstick, so each
    # series is also compared with its own trailing high-percentile day and typical order size.
    df["_nz"] = df["sales"].where(df["sales"] > 0)
    df["q_hi"] = g["sales"].transform(lambda s: s.shift(1).rolling(180, min_periods=60).quantile(0.99))
    df["nz_median"] = df.groupby(["branch_id", "product_id"], sort=False)["_nz"].transform(
        lambda s: s.shift(1).rolling(180, min_periods=5).median()
    )
    df["hi_ratio"] = df["sales"] / df[["q_hi", "nz_median"]].max(axis=1).clip(lower=1.0)
    return df.drop(columns=["_dev", "_nz"])


def _severity(score: float) -> str:
    return "high" if score >= 0.8 else "medium" if score >= 0.5 else "low"


def detect_demand_anomalies(panel: pd.DataFrame, lookback_days: int = 60, seed: int = 42) -> pd.DataFrame:
    df = seasonal_residuals(panel)
    end = df["date"].max()
    recent = df[(df["date"] > end - pd.Timedelta(days=lookback_days)) & df["expected"].notna() & df["robust_z"].notna()].copy()
    if recent.empty:
        return pd.DataFrame()
    recent = recent[recent["q_hi"].notna()]
    if recent.empty:
        return pd.DataFrame()
    X = np.column_stack([recent["robust_z"].clip(-20, 20), recent["log_ratio"], np.log1p(recent["hi_ratio"])])
    iso = IsolationForest(n_estimators=200, contamination=0.01, random_state=seed).fit(X)
    raw = -iso.score_samples(X)
    recent["iforest_score"] = (raw - raw.min()) / (raw.max() - raw.min() + 1e-9)
    recent["iforest_flag"] = iso.predict(X) == -1

    spike = (
        (recent["robust_z"] >= ROBUST_Z_THRESHOLD)
        & (recent["sales"] >= np.maximum(5, 3 * recent["expected"]))
        & (recent["hi_ratio"] >= SPIKE_HI_RATIO)
        & (recent["sales"] >= 3 * recent["nz_median"].fillna(0))
        & (recent["iforest_flag"] | (recent["hi_ratio"] >= 3))
    )
    out = recent[spike].assign(anomaly_type="demand_spike")

    # Demand collapse: trailing 14-day sales far below expectation while the item WAS in stock.
    g = df.groupby(["branch_id", "product_id"], sort=False)
    df["sales_14"] = g["sales"].transform(lambda s: s.rolling(14, min_periods=14).sum())
    df["expected_14"] = g["expected"].transform(lambda s: s.rolling(14, min_periods=14).sum())
    df["in_stock_14"] = g["censored"].transform(lambda s: (~s.astype(bool)).rolling(14, min_periods=14).mean())
    last = df[df["date"] == end]
    collapse = last[(last["expected_14"] >= 20) & (last["sales_14"] <= 0.2 * last["expected_14"]) & (last["in_stock_14"] >= 0.95)]
    collapse = collapse.assign(
        anomaly_type="demand_collapse",
        sales=collapse["sales_14"],
        expected=collapse["expected_14"],
        robust_z=-(collapse["expected_14"] - collapse["sales_14"]) / np.sqrt(collapse["expected_14"].clip(lower=1)),
        iforest_score=np.nan,
    )
    res = pd.concat([out, collapse], ignore_index=True)
    if res.empty:
        return res
    hi = res["hi_ratio"] if "hi_ratio" in res else pd.Series(np.nan, index=res.index)
    res["score"] = np.where(
        res["anomaly_type"] == "demand_spike", np.clip(hi.fillna(1) / 4, 0, 1), np.clip(np.abs(res["robust_z"]) / 10, 0, 1)
    )
    res["severity"] = res["score"].map(_severity)
    res["detection_model"] = np.where(res["anomaly_type"] == "demand_spike", "isolation_forest+robust_z", "robust_window")
    return res[["branch_id", "product_id", "date", "anomaly_type", "sales", "expected", "score", "severity", "detection_model", "robust_z"]]


def detect_stock_anomalies(adjustments: pd.DataFrame, panel: pd.DataFrame) -> pd.DataFrame:
    """Large negative adjustments relative to normal demand = stock lost without matching sales."""
    if adjustments.empty:
        return pd.DataFrame()
    adr = panel.groupby(["branch_id", "product_id"])["demand"].apply(lambda s: s.tail(90).mean()).rename("adr").reset_index()
    adj = adjustments.merge(adr, on=["branch_id", "product_id"], how="left")
    adj["adr"] = adj["adr"].fillna(0).clip(lower=0.25)
    adj["days_of_demand"] = adj["delta"].abs() / adj["adr"]
    flagged = adj[(adj["delta"] < 0) & (adj["days_of_demand"] >= 5) & (adj["delta"].abs() >= 3)].copy()
    if flagged.empty:
        return pd.DataFrame()
    flagged["anomaly_type"] = "unexplained_stock_loss"
    flagged["sales"] = flagged["delta"]
    flagged["expected"] = 0.0
    flagged["score"] = np.clip(flagged["days_of_demand"] / 30, 0.3, 1.0)
    flagged["severity"] = flagged["score"].map(_severity)
    flagged["detection_model"] = "ledger_rule"
    flagged["robust_z"] = np.nan
    return flagged[
        [
            "branch_id",
            "product_id",
            "date",
            "anomaly_type",
            "sales",
            "expected",
            "score",
            "severity",
            "detection_model",
            "robust_z",
            "days_of_demand",
        ]
    ]


def describe(row: pd.Series, sku: str, branch: str) -> str:
    t = row["anomaly_type"]
    if t == "demand_spike":
        return (
            f"{sku} sold {row['sales']:g} units at {branch} on {pd.Timestamp(row['date']).date()}, versus about "
            f"{row['expected']:.1f} expected for that weekday ({row['sales'] / max(row['expected'], 0.1):.1f}x normal)."
        )
    if t == "demand_collapse":
        return (
            f"{sku} sold only {row['sales']:g} units at {branch} over the last 14 days while in stock, "
            f"versus about {row['expected']:.0f} expected. Check pricing, display or a competitor offer."
        )
    return (
        f"{abs(row['sales']):g} units of {sku} were written off at {branch} on {pd.Timestamp(row['date']).date()} "
        f"without matching sales (about {row.get('days_of_demand', 0):.0f} days of normal demand). Verify the adjustment."
    )


def benchmark(features: np.ndarray, labels: np.ndarray, contamination: float = 0.01, seed: int = 42) -> dict[str, dict[str, float]]:
    """Compare Isolation Forest, LOF and robust-z on labelled (e.g. injected) anomalies."""
    from sklearn.metrics import average_precision_score

    iso = IsolationForest(n_estimators=200, contamination=contamination, random_state=seed).fit(features)
    iso_score = -iso.score_samples(features)
    lof = LocalOutlierFactor(n_neighbors=35, contamination=contamination)
    lof.fit_predict(features)
    lof_score = -lof.negative_outlier_factor_
    z_score = np.abs(features[:, 0])
    out = {}
    for name, score in (("isolation_forest", iso_score), ("local_outlier_factor", lof_score), ("robust_z", z_score)):
        k = max(1, int(labels.sum()))
        top = np.argsort(-score)[:k]
        out[name] = {
            "pr_auc": round(float(average_precision_score(labels, score)), 4),
            "precision_at_k": round(float(labels[top].mean()), 4),
        }
    return out
