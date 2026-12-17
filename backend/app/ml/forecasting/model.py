"""Global LightGBM demand forecaster with quantile intervals and SHAP explanations.

One model is trained across all SKU x branch series (a "global" model), which shares
statistical strength between sparse series. Features are computed from a dense
series x day matrix by the *same* code during training and recursive inference, so there
is no training/serving skew.

Outputs per series and day:
* ``mean`` - expected demand (Tweedie objective; used for totals and ordering),
* ``p10`` / ``p90`` - quantile models (alpha 0.1 / 0.9) giving an 80% interval.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import lightgbm as lgb
import numpy as np
import pandas as pd

from app.ml.calendar import holiday_flags, season_flags

FEATURE_SET_VERSION = "fs-1.2"
WARMUP = 30
CALENDAR_FEATURES = ["dow", "month", "dom", "is_holiday", "is_monsoon", "is_avurudu_season"]
DYNAMIC_FEATURES = ["lag_1", "lag_7", "lag_14", "lag_28", "rmean_7", "rmean_30", "rstd_30", "trend_7_30", "nz_frac_30"]
STATIC_FEATURES = ["branch_code", "category_code", "log_price"]
FEATURES = DYNAMIC_FEATURES + CALENDAR_FEATURES + STATIC_FEATURES

FEATURE_PHRASES = {
    "lag_1": "yesterday's sales",
    "lag_7": "sales on the same weekday last week",
    "lag_14": "sales two weeks ago",
    "lag_28": "sales four weeks ago",
    "rmean_7": "recent 7-day sales",
    "rmean_30": "the 30-day sales level",
    "rstd_30": "demand volatility",
    "trend_7_30": "the short-term sales trend",
    "nz_frac_30": "how often the item sells",
    "dow": "the day-of-week pattern",
    "month": "the seasonal (monthly) pattern",
    "dom": "the time of month",
    "is_holiday": "public holidays / Poya days",
    "is_monsoon": "the monsoon season",
    "is_avurudu_season": "the Avurudu season",
    "branch_code": "branch-level sales velocity",
    "category_code": "the product category",
    "log_price": "the selling price",
}


@dataclass
class SeriesMatrix:
    """Dense representation: rows = series, columns = days."""

    keys: pd.DataFrame  # branch_id, product_id (+ static columns)
    dates: pd.DatetimeIndex
    demand: np.ndarray  # S x T, NaN before series start
    observed: np.ndarray  # S x T bool, False where censored / before start

    @classmethod
    def from_panel(cls, panel: pd.DataFrame, static: pd.DataFrame) -> SeriesMatrix:
        wide = panel.pivot_table(index=["branch_id", "product_id"], columns="date", values="demand", aggfunc="sum")
        obs = (
            panel.assign(o=~panel["censored"].astype(bool))
            .pivot_table(index=["branch_id", "product_id"], columns="date", values="o", aggfunc="max")
            .reindex(index=wide.index, columns=wide.columns)
        )
        keys = wide.index.to_frame(index=False)
        keys = keys.merge(static, on=["branch_id", "product_id"], how="left")
        return cls(
            keys=keys,
            dates=pd.DatetimeIndex(wide.columns),
            demand=wide.to_numpy(dtype=float),
            observed=obs.fillna(False).to_numpy(dtype=bool),
        )

    def truncate(self, end_exclusive: int) -> SeriesMatrix:
        return SeriesMatrix(self.keys, self.dates[:end_exclusive], self.demand[:, :end_exclusive], self.observed[:, :end_exclusive])


def _calendar(dates: pd.DatetimeIndex) -> pd.DataFrame:
    cal = pd.DataFrame(index=dates)
    cal["dow"] = dates.dayofweek
    cal["month"] = dates.month
    cal["dom"] = dates.day
    cal["is_holiday"] = holiday_flags(dates).to_numpy()
    cal = cal.join(season_flags(dates))
    return cal


def _static(keys: pd.DataFrame) -> np.ndarray:
    return np.column_stack(
        [
            keys["branch_code"].to_numpy(dtype=float),
            keys["category_code"].to_numpy(dtype=float),
            np.log1p(keys["price"].fillna(0).to_numpy(dtype=float)),
        ]
    )


def _window_features(hist: np.ndarray) -> np.ndarray:
    """Dynamic features for the day right after ``hist`` (S x >=28 columns of history)."""
    with np.errstate(all="ignore"):
        w7, w30 = hist[:, -7:], hist[:, -30:]
        rmean7 = np.nanmean(w7, axis=1)
        rmean30 = np.nanmean(w30, axis=1)
        feats = np.column_stack(
            [
                hist[:, -1],
                hist[:, -7],
                hist[:, -14],
                hist[:, -28],
                rmean7,
                rmean30,
                np.nanstd(w30, axis=1),
                np.where(rmean30 > 0, rmean7 / rmean30, np.nan),
                np.nanmean(w30 > 0, axis=1),
            ]
        )
    return feats


def training_frame(m: SeriesMatrix) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Vectorised equivalent of calling ``_window_features`` for every (series, day)."""
    df = pd.DataFrame(m.demand.T, index=m.dates)  # T x S
    shifted = df.shift(1)
    parts = {
        "lag_1": shifted,
        "lag_7": df.shift(7),
        "lag_14": df.shift(14),
        "lag_28": df.shift(28),
        "rmean_7": shifted.rolling(7, min_periods=7).mean(),
        "rmean_30": shifted.rolling(30, min_periods=30).mean(),
        "rstd_30": shifted.rolling(30, min_periods=30).std(ddof=0),
    }
    parts["trend_7_30"] = (parts["rmean_7"] / parts["rmean_30"]).where(parts["rmean_30"] > 0)
    parts["nz_frac_30"] = (shifted > 0).astype(float).where(shifted.notna()).rolling(30, min_periods=30).mean()
    S, T = m.demand.shape
    dyn = np.stack([parts[f].to_numpy().T for f in DYNAMIC_FEATURES], axis=-1)  # S x T x F
    cal = _calendar(m.dates)[CALENDAR_FEATURES].to_numpy(dtype=float)  # T x C
    cal = np.broadcast_to(cal[None, :, :], (S, T, cal.shape[1]))
    stat = np.broadcast_to(_static(m.keys)[:, None, :], (S, T, len(STATIC_FEATURES)))
    X = np.concatenate([dyn, cal, stat], axis=-1).reshape(S * T, -1)
    y = m.demand.reshape(-1)
    valid = (~np.isnan(X[:, FEATURES.index("rmean_30")])) & (~np.isnan(y)) & m.observed.reshape(-1)
    return X[valid], y[valid], valid


@dataclass
class LGBMForecaster:
    n_estimators: int = 300
    learning_rate: float = 0.05
    num_leaves: int = 31
    seed: int = 42
    models: dict[str, lgb.Booster] = field(default_factory=dict)
    feature_importance: dict[str, float] = field(default_factory=dict)

    def _params(self, objective: str, alpha: float | None = None) -> dict:
        p = {
            "objective": objective,
            "learning_rate": self.learning_rate,
            "num_leaves": self.num_leaves,
            "min_data_in_leaf": 50,
            "feature_fraction": 0.85,
            "bagging_fraction": 0.85,
            "bagging_freq": 1,
            "lambda_l2": 1.0,
            "seed": self.seed,
            "deterministic": True,
            "num_threads": 4,
            "verbose": -1,
        }
        if objective == "tweedie":
            p["tweedie_variance_power"] = 1.3
        if alpha is not None:
            p["alpha"] = alpha
        return p

    def fit(self, m: SeriesMatrix) -> LGBMForecaster:
        X, y, _ = training_frame(m)
        if len(y) < 200:
            raise ValueError("Not enough history to train the forecasting model")
        cat_idx = [FEATURES.index("branch_code"), FEATURES.index("category_code"), FEATURES.index("dow")]
        ds = lgb.Dataset(X, y, feature_name=FEATURES, categorical_feature=cat_idx, free_raw_data=False)
        self.models["mean"] = lgb.train(self._params("tweedie"), ds, num_boost_round=self.n_estimators)
        self.models["p10"] = lgb.train(self._params("quantile", 0.1), ds, num_boost_round=self.n_estimators // 2)
        self.models["p90"] = lgb.train(self._params("quantile", 0.9), ds, num_boost_round=self.n_estimators // 2)
        gain = self.models["mean"].feature_importance(importance_type="gain")
        total = gain.sum() or 1.0
        self.feature_importance = {f: round(float(g / total), 4) for f, g in sorted(zip(FEATURES, gain, strict=True), key=lambda x: -x[1])}
        return self

    def _step_features(self, hist: np.ndarray, day: pd.Timestamp, stat: np.ndarray) -> np.ndarray:
        cal = _calendar(pd.DatetimeIndex([day]))[CALENDAR_FEATURES].to_numpy(dtype=float)
        cal = np.repeat(cal, hist.shape[0], axis=0)
        return np.column_stack([_window_features(hist), cal, stat])

    def predict(self, m: SeriesMatrix, horizon: int) -> dict[str, np.ndarray]:
        """Recursive multi-step forecast. Returns arrays of shape (S, horizon)."""
        hist = m.demand.copy()
        stat = _static(m.keys)
        out = {k: np.zeros((hist.shape[0], horizon)) for k in ("mean", "p10", "p90")}
        self.first_step_X: np.ndarray | None = None
        for h in range(horizon):
            day = m.dates[-1] + pd.Timedelta(days=h + 1)
            X = self._step_features(hist[:, -30:], day, stat)
            if h == 0:
                self.first_step_X = X
            mean = np.clip(self.models["mean"].predict(X), 0, None)
            lo = np.clip(self.models["p10"].predict(X), 0, None)
            hi = np.clip(self.models["p90"].predict(X), 0, None)
            out["mean"][:, h] = mean
            out["p10"][:, h] = np.minimum(lo, mean)
            out["p90"][:, h] = np.maximum(hi, mean)
            hist = np.column_stack([hist, mean])
        return out

    def explain_first_step(self, top_k: int = 3) -> list[list[dict]]:
        """Per-series SHAP contributions (LightGBM TreeSHAP) for the first forecast day."""
        if self.first_step_X is None:
            return []
        contrib = self.models["mean"].predict(self.first_step_X, pred_contrib=True)
        # Tweedie works in log space; contributions are additive on the log scale.
        result = []
        for row in contrib:
            vals = row[:-1]
            order = np.argsort(-np.abs(vals))[:top_k]
            result.append(
                [
                    {
                        "feature": FEATURES[i],
                        "phrase": FEATURE_PHRASES[FEATURES[i]],
                        "contribution": round(float(vals[i]), 4),
                        "direction": "up" if vals[i] > 0 else "down",
                    }
                    for i in order
                    if abs(vals[i]) > 1e-6
                ]
            )
        return result


def horizon_totals(
    mean: np.ndarray, p10: np.ndarray, p90: np.ndarray, days: int, scale: float = 1.0
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Aggregate daily forecasts to an N-day total with an approximate 80% interval.

    Daily sigma is backed out of the p10-p90 width and summed in quadrature (independence
    assumption), then multiplied by ``scale``: a factor calibrated on backtest residuals so the
    interval's realised coverage matches its nominal 80%.
    """
    total = mean[:, :days].sum(axis=1)
    sigma = (p90[:, :days] - p10[:, :days]) / 2.5631
    sd = np.sqrt((sigma**2).sum(axis=1)) * scale
    return total, np.clip(total - 1.2816 * sd, 0, None), total + 1.2816 * sd


def explanation_text(drivers: list[dict], sku: str) -> str:
    if not drivers:
        return f"The forecast for {sku} follows its normal sales level."
    ups = [d["phrase"] for d in drivers if d["direction"] == "up"]
    downs = [d["phrase"] for d in drivers if d["direction"] == "down"]
    parts = []
    if ups:
        parts.append("pushed up by " + _join(ups))
    if downs:
        parts.append("held down by " + _join(downs))
    return f"Tomorrow's expected demand for {sku} is " + "; ".join(parts) + "."


def _join(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]
