"""Baseline forecasters. Every candidate model must beat these on rolling-origin backtests.

All functions take a 2-D array ``history`` (series x days) and return (series x horizon).
"""

from __future__ import annotations

import numpy as np


def seasonal_naive(history: np.ndarray, horizon: int, season: int = 7) -> np.ndarray:
    last = history[:, -season:]
    reps = int(np.ceil(horizon / season))
    return np.tile(last, reps)[:, :horizon]


def moving_average(history: np.ndarray, horizon: int, window: int = 28) -> np.ndarray:
    mean = history[:, -window:].mean(axis=1, keepdims=True)
    return np.repeat(mean, horizon, axis=1)


def exponential_smoothing(history: np.ndarray, horizon: int, alphas: tuple[float, ...] = (0.05, 0.1, 0.2, 0.3, 0.5)) -> np.ndarray:
    """Simple exponential smoothing with per-series alpha chosen by in-sample one-step SSE."""
    n_series, n_days = history.shape
    best_level = np.zeros(n_series)
    best_sse = np.full(n_series, np.inf)
    init = history[:, : min(14, n_days)].mean(axis=1)
    for a in alphas:
        level = init.copy()
        sse = np.zeros(n_series)
        for t in range(n_days):
            err = history[:, t] - level
            sse += err**2
            level = level + a * err
        better = sse < best_sse
        best_sse[better] = sse[better]
        best_level[better] = level[better]
    return np.repeat(best_level[:, None], horizon, axis=1)


def croston_sba(history: np.ndarray, horizon: int, alpha: float = 0.1) -> np.ndarray:
    """Croston's method with the Syntetos-Boylan bias correction, for intermittent demand."""
    n_series, n_days = history.shape
    out = np.zeros(n_series)
    for i in range(n_series):
        y = history[i]
        nz = np.flatnonzero(y > 0)
        if len(nz) == 0:
            continue
        z = y[nz[0]]
        p = float(nz[0] + 1)
        q = 1
        for t in range(nz[0] + 1, n_days):
            if y[t] > 0:
                z = z + alpha * (y[t] - z)
                p = p + alpha * (q - p)
                q = 1
            else:
                q += 1
        out[i] = (1 - alpha / 2) * z / max(p, 1.0)
    return np.repeat(out[:, None], horizon, axis=1)


BASELINES = {
    "seasonal_naive": seasonal_naive,
    "moving_average": moving_average,
    "exponential_smoothing": exponential_smoothing,
    "croston_sba": croston_sba,
}
