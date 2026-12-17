"""Sri Lankan retail calendar features.

Sri Lanka observes a public holiday on every Poya (full-moon) day, plus fixed and
festival holidays. Full moons are computed astronomically (mean synodic month), which is
accurate to within about a day: good enough as a model feature, and it avoids a
hard-coded list that silently expires. Override with an official list when available.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from functools import lru_cache

import pandas as pd

SYNODIC_MONTH = 29.530588853
REFERENCE_FULL_MOON = datetime(2000, 1, 21, 4, 40)  # UTC
COLOMBO_OFFSET = timedelta(hours=5, minutes=30)

FIXED_HOLIDAYS = {(1, 15), (2, 4), (4, 13), (4, 14), (5, 1), (12, 25)}  # Thai Pongal, Independence, Avurudu x2, May Day, Christmas


@lru_cache(maxsize=64)
def poya_days(year: int) -> frozenset[date]:
    days: set[date] = set()
    start = datetime(year, 1, 1)
    k = int((start - REFERENCE_FULL_MOON).total_seconds() / 86400 / SYNODIC_MONTH) - 1
    while True:
        moment = REFERENCE_FULL_MOON + timedelta(days=k * SYNODIC_MONTH) + COLOMBO_OFFSET
        if moment.year > year:
            break
        if moment.year == year:
            days.add(moment.date())
        k += 1
    return frozenset(days)


def is_holiday(d: date) -> bool:
    return (d.month, d.day) in FIXED_HOLIDAYS or d in poya_days(d.year)


def holiday_flags(dates: pd.Series | pd.DatetimeIndex) -> pd.Series:
    idx = pd.DatetimeIndex(dates)
    flags = [is_holiday(ts.date()) for ts in idx]
    return pd.Series(flags, index=getattr(dates, "index", None), dtype="int8")


def season_flags(dates: pd.DatetimeIndex) -> pd.DataFrame:
    """Construction-sector seasonality: SW monsoon (May-Sep) and NE monsoon (Nov-Jan) slow site work."""
    m = dates.month
    return pd.DataFrame(
        {
            "is_avurudu_season": ((m == 3) | (m == 4)).astype("int8"),
            "is_monsoon": (((m >= 5) & (m <= 6)) | (m == 10) | (m == 11)).astype("int8"),
        },
        index=dates,
    )
