"""Rolling-origin backtesting (never random splits: that would leak the future into the past)."""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from app.ml.evaluation.metrics import forecast_metrics, interval_coverage, naive_scale
from app.ml.forecasting.baselines import BASELINES
from app.ml.forecasting.model import WARMUP, LGBMForecaster, SeriesMatrix, horizon_totals


@dataclass
class BacktestResult:
    folds: list[dict] = field(default_factory=list)
    summary: dict[str, dict[str, float]] = field(default_factory=dict)
    champion: str = "seasonal_naive"
    best_baseline: str = "seasonal_naive"
    lgbm_interval_coverage: float | None = None
    lgbm_total7_coverage: float | None = None
    total_interval_scale: float = 1.0

    def to_dict(self) -> dict:
        return {
            "folds": self.folds,
            "summary": self.summary,
            "champion": self.champion,
            "best_baseline": self.best_baseline,
            "lgbm_daily_p10_p90_coverage": self.lgbm_interval_coverage,
            "lgbm_7day_total_p10_p90_coverage": self.lgbm_total7_coverage,
            "total_interval_scale": self.total_interval_scale,
        }


def rolling_origin_backtest(
    m: SeriesMatrix,
    horizon: int = 28,
    folds: int = 3,
    step: int | None = None,
    include_lgbm: bool = True,
    lgbm_kwargs: dict | None = None,
) -> BacktestResult:
    step = step or horizon
    T = m.demand.shape[1]
    min_train = WARMUP + 90
    origins = [T - horizon - i * step for i in range(folds)][::-1]
    origins = [o for o in origins if o >= min_train]
    if not origins:
        raise ValueError("Not enough history for backtesting")

    result = BacktestResult()
    agg: dict[str, dict[str, list[np.ndarray]]] = {}
    coverage, coverage7, ratios = [], [], []
    for origin in origins:
        train = m.truncate(origin)
        actual = np.nan_to_num(m.demand[:, origin : origin + horizon])
        # Only score series that existed at the origin, on days where demand was observed.
        hist = np.nan_to_num(train.demand)
        live = ~np.isnan(train.demand[:, -1])
        mask = m.observed[:, origin : origin + horizon] & live[:, None]
        scale = naive_scale(hist[live])
        preds: dict[str, np.ndarray] = {name: fn(hist, horizon) for name, fn in BASELINES.items()}
        if include_lgbm:
            model = LGBMForecaster(**(lgbm_kwargs or {})).fit(train)
            out = model.predict(train, horizon)
            preds["lightgbm"] = out["mean"]
            coverage.append(interval_coverage(actual[mask], out["p10"][mask], out["p90"][mask]))
            if horizon >= 7:
                tot, lo, hi = horizon_totals(out["mean"], out["p10"], out["p90"], 7)
                act7 = actual[:, :7].sum(axis=1)
                coverage7.append(interval_coverage(act7[live], lo[live], hi[live]))
                half = (hi - tot)[live]
                ok = half > 0
                ratios.append(np.abs(act7[live] - tot[live])[ok] / half[ok])
        fold = {"origin": str(m.dates[origin - 1].date()), "horizon": horizon, "metrics": {}}
        for name, p in preds.items():
            a, pr = actual[live], p[live]
            msk = mask[live]
            met = forecast_metrics(np.where(msk, a, 0), np.where(msk, pr, 0), scale)
            fold["metrics"][name] = {k: round(v, 4) for k, v in met.items()}
            store = agg.setdefault(name, {"a": [], "p": [], "s": []})
            store["a"].append(np.where(msk, a, 0))
            store["p"].append(np.where(msk, pr, 0))
            store["s"].append(np.broadcast_to(scale[:, None], a.shape))
        result.folds.append(fold)

    for name, store in agg.items():
        a = np.concatenate(store["a"])
        p = np.concatenate(store["p"])
        err = np.abs(p - a)
        s = np.concatenate(store["s"])
        met = forecast_metrics(a, p)
        met["mase"] = float((err[s > 0] / s[s > 0]).mean()) if (s > 0).any() else float("nan")
        result.summary[name] = {k: round(v, 4) for k, v in met.items()}
    baselines = {k: v for k, v in result.summary.items() if k != "lightgbm"}
    result.best_baseline = min(baselines, key=lambda k: baselines[k]["wape"])
    result.champion = min(result.summary, key=lambda k: result.summary[k]["wape"])
    if coverage:
        result.lgbm_interval_coverage = round(float(np.mean(coverage)), 4)
    if coverage7:
        result.lgbm_total7_coverage = round(float(np.mean(coverage7)), 4)
        # Split-conformal style calibration: widen total intervals so ~80% of backtest totals fall inside.
        r = np.concatenate(ratios)
        if len(r) >= 20:
            result.total_interval_scale = round(float(np.clip(np.quantile(r, 0.8), 0.5, 4.0)), 3)
    return result
