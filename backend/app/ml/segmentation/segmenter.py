"""Product behaviour segmentation (HDBSCAN, with K-Means fallback).

Segments are *named from measured cluster characteristics* (median frequency, demand
interval, variability, seasonality, recency), never by arbitrarily labelling cluster ids.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.cluster import HDBSCAN, KMeans
from sklearn.preprocessing import RobustScaler

SEGMENT_ACTIONS = {
    "Fast movers": "Maintain availability: never let these run out.",
    "Consistent sellers": "Normal replenishment using reorder points.",
    "Seasonal products": "Plan purchases ahead of the seasonal peak.",
    "Slow movers": "Review purchasing; order smaller quantities.",
    "Dormant products": "Investigate, discount or liquidate.",
    "Volatile products": "Monitor closely; hold extra safety stock.",
}
FEATURE_COLS = ["frequency", "adi", "cv2", "avg_daily_demand", "turnover", "days_since_last_sale", "seasonality", "revenue_share"]


def product_features(panel: pd.DataFrame, products: pd.DataFrame, window_days: int = 365) -> pd.DataFrame:
    """products: product_id, price, cost."""
    end = panel["date"].max()
    p = panel[panel["date"] > end - pd.Timedelta(days=window_days)]
    daily = p.groupby(["product_id", "date"], sort=False).agg(sales=("sales", "sum"), stock=("stock_eod", "sum")).reset_index()
    rows = []
    for pid, g in daily.groupby("product_id", sort=False):
        s = g["sales"].to_numpy()
        nz = s[s > 0]
        last_sale = g.loc[g["sales"] > 0, "date"].max()
        monthly = g.set_index("date")["sales"].resample("MS").mean()
        seasonality = _seasonality(monthly, float(g["sales"].var()))
        rows.append(
            {
                "product_id": pid,
                "frequency": float((s > 0).mean()),
                "adi": float(len(s) / len(nz)) if len(nz) else float(len(s)),
                "cv2": float((nz.std() / nz.mean()) ** 2) if len(nz) > 1 else 0.0,
                "avg_daily_demand": float(s.mean()),
                "avg_stock": float(np.clip(g["stock"], 0, None).mean()),
                "days_since_last_sale": float((end - last_sale).days) if pd.notna(last_sale) else float(len(s)),
                "seasonality": seasonality,
                "units": float(s.sum()),
            }
        )
    f = pd.DataFrame(rows).merge(products[["product_id", "price", "cost"]], on="product_id", how="left")
    f["revenue"] = f["units"] * f["price"].fillna(0)
    f["revenue_share"] = f["revenue"] / max(f["revenue"].sum(), 1e-9)
    days = min(window_days, (end - p["date"].min()).days + 1)
    f["turnover"] = np.where(f["avg_stock"] > 0, f["units"] * (365 / max(days, 1)) / f["avg_stock"], 0.0)
    return f


def _seasonality(monthly: pd.Series, daily_var: float, days_per_month: float = 30.4) -> float:
    """Seasonality strength in [0, 1].

    Compares the variance of monthly mean sales with the variance pure day-to-day noise
    would produce (daily_var / days_per_month). F ~ 1 means no seasonality; the score is
    1 - 1/F, so F = 4 (between-month variance 4x the noise level) scores 0.75.
    Needs at least 9 months of history.
    """
    monthly = monthly.dropna()
    if len(monthly) < 9 or daily_var <= 0 or monthly.mean() <= 0:
        return 0.0
    f = float(monthly.var()) / (daily_var / days_per_month)
    amplitude = float((monthly.max() - monthly.min()) / monthly.mean())
    return round(max(0.0, 1 - 1 / f), 4) if f > 1 and amplitude >= 0.35 else 0.0


def name_segment(med: pd.Series, demand_q75: float) -> str:
    if med["days_since_last_sale"] >= 90:
        return "Dormant products"
    if med["frequency"] >= 0.6 and med["avg_daily_demand"] >= demand_q75:
        return "Fast movers"
    if med["seasonality"] >= 0.75 and med["frequency"] >= 0.15:
        return "Seasonal products"
    if med["cv2"] >= 0.49 and med["frequency"] >= 0.2:
        return "Volatile products"
    if med["frequency"] < 0.25 or med["adi"] >= 4:
        return "Slow movers"
    return "Consistent sellers"


def rationale(row: pd.Series, segment: str) -> str:
    return (
        f"Sells on {row['frequency']:.0%} of days (about {row['avg_daily_demand']:.1f}/day), "
        f"demand variability CV²={row['cv2']:.2f}, last sale {row['days_since_last_sale']:.0f} days ago, "
        f"turnover {row['turnover']:.1f}x/yr. {SEGMENT_ACTIONS[segment]}"
    )


def segment_products(features: pd.DataFrame, seed: int = 42) -> tuple[pd.DataFrame, dict]:
    f = features.copy()
    X = np.column_stack(
        [
            f["frequency"],
            np.log1p(f["adi"]),
            np.log1p(f["cv2"]),
            np.log1p(f["avg_daily_demand"]),
            np.log1p(f["turnover"]),
            np.log1p(f["days_since_last_sale"]),
            f["seasonality"],
            np.sqrt(f["revenue_share"]),
        ]
    )
    Xs = RobustScaler().fit_transform(X)
    algo = "hdbscan"
    labels = np.full(len(f), -1)
    if len(f) >= 20:
        labels = HDBSCAN(min_cluster_size=max(5, len(f) // 25), min_samples=3, copy=True).fit_predict(Xs)
    if (labels >= 0).sum() < len(f) * 0.3:
        algo = "kmeans"
        k = int(np.clip(len(f) // 15, 2, 6)) if len(f) >= 4 else 1
        labels = KMeans(n_clusters=k, n_init=10, random_state=seed).fit_predict(Xs) if k > 1 else np.zeros(len(f), int)
    f["cluster_label"] = labels
    q75 = float(f["avg_daily_demand"].quantile(0.75))
    names = {}
    for lab, g in f[f["cluster_label"] >= 0].groupby("cluster_label"):
        names[lab] = name_segment(g[FEATURE_COLS].median(), q75)
    # A cluster's name describes its median product. Keep it for a member only when the member's own
    # figures agree; otherwise name the product from its own characteristics, so every label (and its
    # rationale) is true for the product it is attached to.
    own = [name_segment(row[FEATURE_COLS], q75) for _, row in f.iterrows()]
    f["segment"] = [names[lab] if lab >= 0 and names[lab] == mine else mine for lab, mine in zip(labels, own, strict=True)]
    agreement = float(np.mean([lab >= 0 and names[lab] == mine for lab, mine in zip(labels, own, strict=True)]))
    f["rationale"] = [rationale(r, r["segment"]) for _, r in f.iterrows()]
    meta = {
        "algorithm": algo,
        "clusters": int(len(set(labels)) - (1 if -1 in labels else 0)),
        "noise_points": int((labels == -1).sum()),
        "cluster_label_agreement": round(agreement, 3),
        "segment_counts": f["segment"].value_counts().to_dict(),
    }
    return f, meta
