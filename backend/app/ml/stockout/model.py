"""Stockout risk: probability that a branch runs out of a product within the next N days.

Labels come from *actual ledger history*: for each past in-stock day t, did stock reach
zero within (t, t+N]? We never fabricate labels from current inventory.

Candidates: a logistic-regression baseline on days-of-cover and a gradient-boosted
classifier (LightGBM; XGBoost is a drop-in alternative behind the same interface).
Probabilities are Platt-calibrated on a later time slice, and the decision threshold
minimises cost-weighted errors (missing a stockout costs more than a false alarm).
When there is too little stockout history, an analytical probability is used:
P(demand over the horizon > available stock) under a normal approximation.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import lightgbm as lgb
import numpy as np
import pandas as pd
from scipy.stats import norm
from sklearn.linear_model import LogisticRegression

from app.ml.evaluation.metrics import classification_metrics

FEATURES = [
    "stock",
    "days_of_cover",
    "rmean_7",
    "rmean_28",
    "rstd_28",
    "lead_time",
    "net_move_7",
    "stockouts_90",
    "forecast_h",
    "cover_vs_lead",
    "inbound",
    "position_cover",
]
MIN_POSITIVES = 40
FN_COST = 5.0


def build_features(panel: pd.DataFrame, lead_times: pd.Series, horizon: int) -> pd.DataFrame:
    """Per (series, day) features using only information available at the end of that day.

    ``panel`` may carry an ``inbound`` column (stock on open purchase orders that day).
    """
    df = panel.sort_values(["branch_id", "product_id", "date"]).copy()
    if "inbound" not in df:
        df["inbound"] = 0.0
    g = df.groupby(["branch_id", "product_id"], sort=False)
    df["stock"] = df["stock_eod"].clip(lower=0)
    df["rmean_7"] = g["demand"].transform(lambda s: s.rolling(7, min_periods=3).mean())
    df["rmean_28"] = g["demand"].transform(lambda s: s.rolling(28, min_periods=7).mean())
    df["rstd_28"] = g["demand"].transform(lambda s: s.rolling(28, min_periods=7).std(ddof=0))
    df["net_move_7"] = g["stock_eod"].transform(lambda s: s.diff(7))
    df["stockouts_90"] = g["censored"].transform(lambda s: s.astype(float).rolling(90, min_periods=1).sum())
    df["lead_time"] = df["product_id"].map(lead_times).fillna(14).astype(float)
    rate = df[["rmean_7", "rmean_28"]].max(axis=1).fillna(0)
    df["days_of_cover"] = np.where(rate > 0, df["stock"] / rate.clip(lower=1e-6), 365.0).clip(max=365)
    df["forecast_h"] = rate * horizon
    df["cover_vs_lead"] = df["days_of_cover"] / df["lead_time"].clip(lower=1)
    df["position_cover"] = np.where(rate > 0, (df["stock"] + df["inbound"]) / rate.clip(lower=1e-6), 365.0).clip(max=365)
    # Label: stock hits zero within the next `horizon` days (actual evidence from the ledger).
    future_min = g["stock_eod"].transform(lambda s: s[::-1].rolling(horizon, min_periods=1).min()[::-1].shift(-1))
    df["label"] = (future_min <= 0).astype(float)
    incomplete = df["date"] > df["date"].max() - pd.Timedelta(days=horizon)
    df.loc[future_min.isna() | incomplete, "label"] = np.nan
    return df


def analytic_probability(stock: np.ndarray, mean_rate: np.ndarray, std_rate: np.ndarray, horizon: int) -> np.ndarray:
    mu = mean_rate * horizon
    sd = np.sqrt(np.maximum(std_rate, 0.0) ** 2 * horizon + 1e-6)
    p = 1 - norm.cdf((stock - mu) / sd)
    return np.where(stock <= 0, 1.0, p)


@dataclass
class StockoutModel:
    horizon: int = 7
    seed: int = 42
    kind: str = "analytic"
    model: lgb.Booster | None = None
    calibrator: LogisticRegression | None = None
    threshold: float = 0.5
    metrics: dict = field(default_factory=dict)

    def fit(self, feats: pd.DataFrame, sample_every: int = 3) -> StockoutModel:
        d = feats[(feats["stock"] > 0) & feats["label"].notna() & feats["rmean_28"].notna()]
        d = d[d["date"].dt.dayofyear % sample_every == 0]
        if d.empty or d["label"].sum() < MIN_POSITIVES:
            self.kind = "analytic"
            self.metrics = {
                "note": "Too few historical stockouts to train a classifier; using the analytical model.",
                "positives": int(d["label"].sum()) if not d.empty else 0,
            }
            return self
        dates = np.sort(d["date"].unique())
        t1, t2 = dates[int(len(dates) * 0.6)], dates[int(len(dates) * 0.8)]
        train, calib, test = d[d["date"] < t1], d[(d["date"] >= t1) & (d["date"] < t2)], d[d["date"] >= t2]
        # Gap of `horizon` days between slices so labels do not overlap across the split.
        calib = calib[calib["date"] >= t1 + np.timedelta64(self.horizon, "D")]
        test = test[test["date"] >= t2 + np.timedelta64(self.horizon, "D")]
        X = lambda f: f[FEATURES].to_numpy(dtype=float)

        base = LogisticRegression(max_iter=500).fit(np.log1p(train[["days_of_cover"]]), train["label"])
        base_p = base.predict_proba(np.log1p(test[["days_of_cover"]]))[:, 1]

        params = {
            "objective": "binary",
            "learning_rate": 0.05,
            "num_leaves": 31,
            "min_data_in_leaf": 40,
            "feature_fraction": 0.9,
            "bagging_fraction": 0.8,
            "bagging_freq": 1,
            "seed": self.seed,
            "deterministic": True,
            "num_threads": 4,
            "verbose": -1,
            "scale_pos_weight": float((train["label"] == 0).sum() / max(train["label"].sum(), 1)) ** 0.5,
        }
        self.model = lgb.train(params, lgb.Dataset(X(train), train["label"], feature_name=FEATURES), num_boost_round=300)
        raw_c = self.model.predict(X(calib), raw_score=True)
        self.calibrator = LogisticRegression().fit(raw_c.reshape(-1, 1), calib["label"])
        p_c = self.calibrator.predict_proba(raw_c.reshape(-1, 1))[:, 1]
        grid = np.linspace(0.05, 0.9, 35)
        costs = [classification_metrics(calib["label"].to_numpy(), p_c, t, FN_COST)["cost_weighted_errors"] for t in grid]
        self.threshold = float(grid[int(np.argmin(costs))])

        self.kind = "gbm"
        p_t = self.predict_proba(test)
        analytic_t = analytic_probability(
            test["stock"].to_numpy(), test["rmean_28"].to_numpy(), test["rstd_28"].fillna(0).to_numpy(), self.horizon
        )
        y = test["label"].to_numpy()
        self.metrics = {
            "gbm": classification_metrics(y, p_t, self.threshold, FN_COST),
            "logistic_baseline": classification_metrics(y, base_p, self.threshold, FN_COST),
            "analytic": classification_metrics(y, analytic_t, self.threshold, FN_COST),
            "train_rows": len(train),
            "test_rows": len(test),
        }
        best_other = max(self.metrics["logistic_baseline"]["pr_auc"], self.metrics["analytic"]["pr_auc"])
        self.kind = "gbm" if self.metrics["gbm"]["pr_auc"] >= best_other else "analytic"
        self.metrics["selected"] = self.kind
        return self

    def predict_proba(self, feats: pd.DataFrame) -> np.ndarray:
        stock = feats["stock"].to_numpy(dtype=float)
        if self.kind == "gbm" and self.model is not None and self.calibrator is not None:
            raw = self.model.predict(feats[FEATURES].to_numpy(dtype=float), raw_score=True)
            p = self.calibrator.predict_proba(raw.reshape(-1, 1))[:, 1]
        else:
            p = analytic_probability(stock, feats["rmean_28"].fillna(0).to_numpy(), feats["rstd_28"].fillna(0).to_numpy(), self.horizon)
        return np.where(stock <= 0, 1.0, p)

    @property
    def version(self) -> str:
        return f"stockout-{self.kind}-h{self.horizon}"


def risk_level(p: float, stock: float) -> str:
    if stock <= 0:
        return "critical"
    return "high" if p >= 0.6 else "medium" if p >= 0.3 else "low"
