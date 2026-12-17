"""Forecast and classification metrics."""

from __future__ import annotations

import numpy as np


def forecast_metrics(actual: np.ndarray, pred: np.ndarray, scale: np.ndarray | float | None = None) -> dict[str, float]:
    """WAPE, MAE, RMSE, bias and MASE.

    ``scale`` is the in-sample MAE of the seasonal-naive forecast (per series or scalar),
    which makes MASE comparable across products with very different volumes.
    """
    a = np.asarray(actual, dtype=float)
    p = np.asarray(pred, dtype=float)
    err = p - a
    total = np.abs(a).sum()
    out = {
        "wape": float(np.abs(err).sum() / total) if total > 0 else float("nan"),
        "mae": float(np.abs(err).mean()),
        "rmse": float(np.sqrt((err**2).mean())),
        "bias": float(err.sum() / total) if total > 0 else float("nan"),
    }
    if scale is not None:
        s = np.asarray(scale, dtype=float)
        if s.ndim == 1 and a.ndim == 2:
            s = s[:, None]
        valid = np.broadcast_to(s, a.shape) > 0
        out["mase"] = float((np.abs(err)[valid] / np.broadcast_to(s, a.shape)[valid]).mean()) if valid.any() else float("nan")
    return out


def interval_coverage(actual: np.ndarray, lo: np.ndarray, hi: np.ndarray) -> float:
    a = np.asarray(actual)
    return float(((a >= lo) & (a <= hi)).mean())


def naive_scale(history: np.ndarray, season: int = 7) -> np.ndarray:
    if history.shape[1] <= season:
        return np.ones(history.shape[0])
    return np.abs(history[:, season:] - history[:, :-season]).mean(axis=1)


def classification_metrics(y: np.ndarray, prob: np.ndarray, threshold: float, fn_cost: float = 5.0) -> dict[str, float]:
    from sklearn.metrics import average_precision_score, brier_score_loss

    y = np.asarray(y).astype(int)
    pred = (prob >= threshold).astype(int)
    tp = int(((pred == 1) & (y == 1)).sum())
    fp = int(((pred == 1) & (y == 0)).sum())
    fn = int(((pred == 0) & (y == 1)).sum())
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "pr_auc": round(float(average_precision_score(y, prob)), 4) if y.any() else float("nan"),
        "brier": round(float(brier_score_loss(y, prob)), 4),
        "cost_weighted_errors": float(fp + fn_cost * fn),
        "threshold": round(threshold, 3),
        "positives": int(y.sum()),
        "n": len(y),
    }
