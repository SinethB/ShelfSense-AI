"""Vectorised value parsers. Each returns a Series where unparseable values become NaN/NaT."""

from __future__ import annotations

import re

import numpy as np
import pandas as pd

_NUM_JUNK = re.compile(r"(?i)(rs\.?|lkr|usd|\$|,|\s)")
UNIT_ALIASES = {
    "pc": "pcs",
    "pcs": "pcs",
    "piece": "pcs",
    "pieces": "pcs",
    "nos": "pcs",
    "no": "pcs",
    "ea": "pcs",
    "each": "pcs",
    "sqm": "sqm",
    "m2": "sqm",
    "sq m": "sqm",
    "sqft": "sqft",
    "sq ft": "sqft",
    "ft2": "sqft",
    "kg": "kg",
    "kgs": "kg",
    "l": "l",
    "ltr": "l",
    "litre": "l",
    "liter": "l",
    "m": "m",
    "mtr": "m",
    "metre": "m",
    "box": "box",
    "boxes": "box",
    "bag": "bag",
    "bags": "bag",
    "roll": "roll",
    "set": "set",
    "pkt": "pack",
    "pack": "pack",
}


def clean_str(s: pd.Series, max_len: int = 250) -> pd.Series:
    out = s.astype(str).str.strip().str.replace(r"\s+", " ", regex=True)
    # Neutralise spreadsheet formula injection if this text is ever exported again.
    out = out.where(~out.str.match(r"^[=+@\t\r]"), "'" + out)
    return out.str.slice(0, max_len)


def normalise_code(s: pd.Series) -> pd.Series:
    return s.astype(str).str.strip().str.upper().str.replace(r"\s+", "", regex=True).str.slice(0, 100)


def parse_number(s: pd.Series) -> pd.Series:
    raw = s.astype(str).str.strip()
    neg_paren = raw.str.match(r"^\(.*\)$")
    cleaned = raw.str.replace(_NUM_JUNK, "", regex=True).str.strip("()")
    num = pd.to_numeric(cleaned.replace("", np.nan), errors="coerce")
    return num.where(~neg_paren, -num)


def parse_date(s: pd.Series) -> pd.Series:
    """Parse dates; Sri Lankan exports are usually day-first. ISO strings are handled first."""
    raw = s.astype(str).str.strip().replace("", np.nan)
    iso = pd.to_datetime(raw, errors="coerce", format="ISO8601")
    dayfirst = pd.to_datetime(raw.where(iso.isna()), errors="coerce", dayfirst=True, format="mixed")
    return iso.fillna(dayfirst)


def normalise_unit(s: pd.Series) -> pd.Series:
    low = s.astype(str).str.strip().str.lower()
    return low.map(lambda u: UNIT_ALIASES.get(u, u) if u else "")
