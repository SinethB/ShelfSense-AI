"""Daily modelling panel at grain business + branch + product + date.

Inputs are plain DataFrames so this module is independent of the API and the database.

The panel distinguishes three situations that naive pipelines conflate:
* genuine zero demand (in stock, nothing sold),
* stockout-constrained days (no stock at the start of the day -> sales are *censored*),
* days before the series existed (dropped).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

SERIES = ["branch_id", "product_id"]


def build_panel(
    sales: pd.DataFrame,
    movements: pd.DataFrame,
    end: pd.Timestamp | None = None,
    min_history_days: int = 0,
) -> pd.DataFrame:
    """Build the daily panel.

    sales:     columns branch_id, product_id, date, qty            (gross units sold, returns excluded)
    movements: columns branch_id, product_id, date, delta           (all ledger movements, signed)
    """
    if movements.empty:
        return pd.DataFrame(columns=[*SERIES, "date", "sales", "stock_eod", "stock_sod", "censored", "demand"])
    mv = movements.assign(date=pd.to_datetime(movements["date"]).dt.normalize())
    sl = sales.assign(date=pd.to_datetime(sales["date"]).dt.normalize()) if not sales.empty else sales
    end = pd.Timestamp(end).normalize() if end is not None else mv["date"].max()

    daily_delta = mv.groupby([*SERIES, "date"], sort=False)["delta"].sum()
    daily_sales = sl.groupby([*SERIES, "date"], sort=False)["qty"].sum() if not sl.empty else pd.Series(dtype=float)

    starts = mv.groupby(SERIES)["date"].min()
    frames = []
    for (branch_id, product_id), start in starts.items():
        if (end - start).days < min_history_days:
            continue
        idx = pd.date_range(start, end, freq="D")
        frames.append(pd.DataFrame({"branch_id": branch_id, "product_id": product_id, "date": idx}))
    if not frames:
        return pd.DataFrame(columns=[*SERIES, "date", "sales", "stock_eod", "stock_sod", "censored", "demand"])
    panel = pd.concat(frames, ignore_index=True)
    key = pd.MultiIndex.from_frame(panel[[*SERIES, "date"]])
    panel["delta"] = daily_delta.reindex(key).fillna(0.0).to_numpy()
    panel["sales"] = daily_sales.reindex(key).fillna(0.0).to_numpy() if len(daily_sales) else 0.0
    panel["stock_eod"] = panel.groupby(SERIES, sort=False)["delta"].cumsum()
    panel["stock_sod"] = panel["stock_eod"] - panel["delta"]
    # Censored: no stock all day (none at the start, none received) and nothing sold -> demand unobserved.
    panel["censored"] = (panel["stock_sod"] <= 0) & (panel["stock_eod"] <= 0) & (panel["sales"] <= 0)
    panel["demand"] = clean_demand(panel)
    return panel.drop(columns=["delta"])


def clean_demand(panel: pd.DataFrame, window: int = 28) -> pd.Series:
    """Replace censored observations with the series' recent uncensored mean (an estimate of lost demand)."""
    observed = panel["sales"].where(~panel["censored"])
    recent_mean = (
        observed.groupby([panel["branch_id"], panel["product_id"]], sort=False)
        .transform(lambda s: s.shift(1).rolling(window, min_periods=3).mean())
        .fillna(0.0)
    )
    return observed.fillna(recent_mean).clip(lower=0.0)


def intermittency(demand: np.ndarray) -> tuple[float, float]:
    """Syntetos-Boylan classification inputs: ADI (avg demand interval) and CV^2 of non-zero demand."""
    nz = demand[demand > 0]
    if len(nz) == 0:
        return float("inf"), 0.0
    adi = len(demand) / len(nz)
    cv2 = float((nz.std() / nz.mean()) ** 2) if len(nz) > 1 and nz.mean() > 0 else 0.0
    return float(adi), cv2


def add_inbound(panel: pd.DataFrame, orders: pd.DataFrame) -> pd.DataFrame:
    """Stock on order (placed, not yet received) per series and day.

    orders: branch_id, product_id, order_date, received_date (NaT = still open), quantity
    """
    if orders.empty:
        return panel.assign(inbound=0.0)
    o = orders.copy()
    o["order_date"] = pd.to_datetime(o["order_date"]).dt.normalize()
    o["received_date"] = pd.to_datetime(o["received_date"]).dt.normalize()
    ev = pd.concat(
        [
            o[["branch_id", "product_id", "order_date", "quantity"]].rename(columns={"order_date": "date"}),
            o.dropna(subset=["received_date"])
            .assign(quantity=lambda x: -x["quantity"])[["branch_id", "product_id", "received_date", "quantity"]]
            .rename(columns={"received_date": "date"}),
        ]
    )
    daily = ev.groupby([*SERIES, "date"])["quantity"].sum()
    key = pd.MultiIndex.from_frame(panel[[*SERIES, "date"]])
    delta = pd.Series(daily.reindex(key).fillna(0.0).to_numpy(), index=panel.index)
    # Orders placed before the panel starts are not visible; clip at zero.
    inbound = delta.groupby([panel["branch_id"], panel["product_id"]], sort=False).cumsum().clip(lower=0.0)
    return panel.assign(inbound=inbound.to_numpy())
