"""Dataset A: synthetic Sri Lankan hardware / tile retailer.

Realistic enough to exercise every pipeline: multi-branch, seasonal and weekly patterns,
Poya days, intermittent big-ticket items, lumpy tile orders (sqm), supplier lead times,
an inventory policy that genuinely runs out of stock (censored sales), customer returns,
and *labelled* injected anomalies (demand spikes, unexplained stock losses) so detectors
can be evaluated.  Fully reproducible from a seed.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

import numpy as np
import pandas as pd

from app.ml.calendar import is_holiday

CATEGORIES = [
    # name, unit, price range (LKR), base transactions/day, units per transaction, seasonal profile
    ("Floor Tiles", "sqm", (2400, 9500), 0.6, ("gamma", 14), "tiles"),
    ("Wall Tiles", "sqm", (1900, 7800), 0.55, ("gamma", 10), "tiles"),
    ("Sanitaryware", "pcs", (14000, 95000), 0.25, ("geom", 1.1), "build"),
    ("Bathroom Fittings", "pcs", (2800, 26000), 0.7, ("geom", 1.4), "build"),
    ("Electrical", "pcs", (150, 4800), 2.2, ("geom", 3.0), "flat"),
    ("Plumbing", "pcs", (220, 6500), 1.8, ("geom", 2.5), "build"),
    ("Paint", "l", (1800, 14500), 0.9, ("geom", 2.2), "paint"),
    ("Cement & Building", "bag", (2350, 3300), 1.6, ("gamma", 9), "build"),
    ("Tile Adhesive & Grout", "bag", (1200, 4600), 1.0, ("gamma", 4), "tiles"),
    ("Tools", "pcs", (900, 16500), 0.5, ("geom", 1.2), "flat"),
]
SEASON = {  # month multipliers (Jan..Dec)
    "tiles": [1.25, 1.2, 1.35, 1.2, 0.8, 0.75, 0.95, 1.0, 0.95, 0.85, 0.8, 1.05],
    "build": [1.2, 1.15, 1.25, 1.05, 0.8, 0.75, 0.95, 1.0, 1.0, 0.85, 0.8, 0.95],
    "paint": [1.0, 1.0, 1.3, 1.25, 0.8, 0.8, 0.9, 0.95, 0.95, 0.9, 1.1, 1.45],
    "flat": [1.0] * 12,
}
DOW = np.array([1.0, 1.0, 1.0, 1.05, 1.15, 1.35, 0.45])  # Mon..Sun
BRANCHES = [("COL", "Colombo Main", "Colombo", 1.3), ("KDY", "Kandy", "Kandy", 0.9), ("GLE", "Galle", "Galle", 0.7)]
SUPPLIERS = [
    ("SUP-LANKA-TILE", "Lanka Tile Distributors", 7, 2),
    ("SUP-ROCELL", "Ceramic Imports Lanka", 21, 6),
    ("SUP-SANIT", "Sanitary Solutions (Pvt) Ltd", 14, 4),
    ("SUP-ELEC", "Electro Wholesale Colombo", 5, 1),
    ("SUP-PIPE", "Pipeline Plumbing Supplies", 6, 2),
    ("SUP-PAINT", "Island Paints Distribution", 10, 3),
    ("SUP-CEMENT", "Holcim Dealer Network", 4, 1),
    ("SUP-TOOLS", "ProTools Importers", 25, 7),
]
CATEGORY_SUPPLIER = {
    "Floor Tiles": ["SUP-LANKA-TILE", "SUP-ROCELL"],
    "Wall Tiles": ["SUP-LANKA-TILE", "SUP-ROCELL"],
    "Sanitaryware": ["SUP-SANIT"],
    "Bathroom Fittings": ["SUP-SANIT"],
    "Electrical": ["SUP-ELEC"],
    "Plumbing": ["SUP-PIPE"],
    "Paint": ["SUP-PAINT"],
    "Cement & Building": ["SUP-CEMENT"],
    "Tile Adhesive & Grout": ["SUP-LANKA-TILE", "SUP-CEMENT"],
    "Tools": ["SUP-TOOLS"],
}
SIZES = ["30x30", "60x60", "30x60", "40x40", "60x120"]
COLOURS = ["Ivory", "Beige", "Grey", "White", "Charcoal", "Walnut", "Marble"]
GRADES = ["A", "A", "A", "B"]


@dataclass
class SyntheticDataset:
    branches: pd.DataFrame
    suppliers: pd.DataFrame
    products: pd.DataFrame
    opening: pd.DataFrame
    sales: pd.DataFrame
    purchases: pd.DataFrame
    adjustments: pd.DataFrame
    labels: pd.DataFrame  # injected anomalies
    start: date
    end: date


def generate(n_products: int = 120, days: int = 480, end: date | None = None, seed: int = 7) -> SyntheticDataset:
    rng = np.random.default_rng(seed)
    end = end or (date.today() - timedelta(days=1))
    start = end - timedelta(days=days - 1)
    dates = pd.date_range(start, end, freq="D")

    suppliers = pd.DataFrame(SUPPLIERS, columns=["code", "name", "lead_time_days", "lead_time_std_days"])
    suppliers["contact_email"] = suppliers["code"].str.lower().str.replace("sup-", "orders@") + ".example.lk"
    branches = pd.DataFrame([(c, n, city) for c, n, city, _ in BRANCHES], columns=["code", "name", "city"])
    branch_mult = np.array([m for *_, m in BRANCHES])

    # --- products -----------------------------------------------------------------------
    cat_weights = np.array([0.18, 0.14, 0.06, 0.1, 0.14, 0.12, 0.08, 0.05, 0.06, 0.07])
    cat_idx = rng.choice(len(CATEGORIES), size=n_products, p=cat_weights / cat_weights.sum())
    prods = []
    for i, ci in enumerate(cat_idx):
        name, unit, (lo, hi), rate, size_spec, season = CATEGORIES[ci]
        price = float(np.round(rng.uniform(lo, hi), -1))
        cost = float(np.round(price * rng.uniform(0.62, 0.78), -1))
        sup = rng.choice(CATEGORY_SUPPLIER[name])
        sup_row = suppliers.set_index("code").loc[sup]
        prefix = "".join(w[0] for w in name.replace("&", "").split())[:3].upper()
        attrs = {}
        if unit == "sqm":
            attrs = {"size": rng.choice(SIZES), "colour": rng.choice(COLOURS), "grade": rng.choice(GRADES)}
        pack = {"sqm": 1.44, "bag": 1, "l": 4 if rng.random() < 0.5 else 1, "pcs": float(rng.choice([1, 1, 5, 10]))}[unit]
        prods.append(
            {
                "sku": f"{prefix}-{1000 + i}",
                "name": f"{name.rstrip('s')} {attrs.get('size', '')} {attrs.get('colour', '')} #{i + 1}".replace("  ", " ").strip(),
                "category": name,
                "unit": unit,
                "brand": rng.choice(["Lanka", "Rocell", "Royal", "Dulux", "Orange", "Anton", "Kelani", "S-lon", "Generic"]),
                "selling_price": price,
                "unit_cost": cost,
                "supplier_code": sup,
                "lead_time_days": int(sup_row["lead_time_days"]),
                "lead_time_std": float(sup_row["lead_time_std_days"]),
                "minimum_order_qty": float({"sqm": 50, "bag": 20, "l": 8, "pcs": 10}[unit] * (0.5 if price > 20000 else 1)),
                "pack_size": pack,
                "rate": rate * rng.lognormal(-0.2, 0.8),
                "size_spec": size_spec,
                "season": season,
                "size": attrs.get("size", ""),
                "colour": attrs.get("colour", ""),
                "grade": attrs.get("grade", ""),
            }
        )
    products = pd.DataFrame(prods)
    # A few products go dormant part-way through (discontinued / out of fashion).
    dormant = rng.choice(n_products, size=max(2, n_products // 20), replace=False)
    dormant_from = {int(p): int(rng.integers(days // 2, days - 100)) for p in dormant}

    # --- simulate demand, stock and purchasing per (branch, product) ---------------------------------
    nB, nP, nT = len(BRANCHES), n_products, len(dates)
    month_idx = dates.month.to_numpy() - 1
    dow_idx = dates.dayofweek.to_numpy()
    holiday = np.array([is_holiday(d.date()) for d in dates])
    trend = np.linspace(0.9, 1.1, nT)

    lam = np.zeros((nB, nP, nT))
    for p, row in products.iterrows():
        season = np.array(SEASON[row["season"]])[month_idx]
        base = row["rate"] * season * DOW[dow_idx] * np.where(holiday, 0.55, 1.0) * trend
        for b in range(nB):
            lam[b, p] = base * branch_mult[b] * rng.uniform(0.75, 1.25)
        if p in dormant_from:
            lam[:, p, dormant_from[p] :] *= 0.02

    # Injected demand spikes (labelled) in the last 90 days.
    labels = []
    for _ in range(max(6, n_products // 8)):
        b, p = int(rng.integers(nB)), int(rng.integers(nP))
        t = int(rng.integers(nT - 90, nT - 2))
        lam[b, p, t] *= rng.uniform(7, 12) + 6 / max(lam[b, p, t], 0.2)
        labels.append({"branch": BRANCHES[b][0], "sku": products.at[p, "sku"], "date": dates[t].date(), "type": "demand_spike"})

    n_tx = rng.poisson(lam)
    units = np.zeros_like(lam)
    for p, row in products.iterrows():
        kind, mean = row["size_spec"]
        k = n_tx[:, p, :]
        if kind == "gamma":
            units[:, p, :] = np.where(k > 0, rng.gamma(shape=np.maximum(k, 1) * 2.0, scale=mean / 2.0), 0)
        else:
            units[:, p, :] = np.where(k > 0, k + rng.negative_binomial(np.maximum(k, 1), 1 / mean), 0)
        units[:, p, :] = np.round(units[:, p, :], 1 if row["unit"] == "sqm" else 0)

    sales_rows, purchase_rows, opening_rows, adj_rows = [], [], [], []
    po_counter = 0
    for b in range(nB):
        for p, row in products.iterrows():
            mu = max(lam[b, p].mean() * max(row["size_spec"][1], 1), 0.05)
            L = row["lead_time_days"]
            policy = rng.choice([0.55, 0.8, 1.0, 1.2], p=[0.2, 0.3, 0.35, 0.15])  # some branches under-stock
            rop = mu * (L + 5) * policy
            order_up = rop + mu * 30
            stock = float(np.round(order_up * rng.uniform(0.6, 1.1)))
            opening_rows.append(
                {"date": (start - timedelta(days=1)).isoformat(), "branch_code": BRANCHES[b][0], "sku": row["sku"], "quantity": stock}
            )
            pipeline: list[tuple[int, float, int]] = []  # (arrival_t, qty, order_t)
            for t in range(nT):
                for arr in [x for x in pipeline if x[0] == t]:
                    stock += arr[1]
                    po_counter += 1
                    purchase_rows.append(
                        {
                            "po_number": f"PO-{BRANCHES[b][0]}-{po_counter:06d}",
                            "order_date": dates[arr[2]].date().isoformat(),
                            "branch_code": BRANCHES[b][0],
                            "sku": row["sku"],
                            "quantity": arr[1],
                            "unit_cost": row["unit_cost"],
                            "supplier_code": row["supplier_code"],
                            "expected_date": (dates[arr[2]] + pd.Timedelta(days=L)).date().isoformat(),
                            "received_date": dates[t].date().isoformat(),
                        }
                    )
                pipeline = [x for x in pipeline if x[0] != t]
                want = units[b, p, t]
                sold = float(min(want, max(stock, 0)))
                if row["unit"] != "sqm":
                    sold = float(np.floor(sold))
                if sold > 0:
                    sales_rows.append((t, BRANCHES[b][0], row["sku"], sold, row["selling_price"]))
                    stock -= sold
                inbound = sum(x[1] for x in pipeline)
                if stock + inbound <= rop and (p not in dormant_from or t < dormant_from[p]):
                    qty = max(order_up - stock - inbound, row["minimum_order_qty"])
                    qty = float(np.ceil(qty / row["pack_size"]) * row["pack_size"])
                    lt = max(1, round(rng.normal(L, row["lead_time_std"])))
                    if t + lt < nT:
                        pipeline.append((t + lt, round(qty, 2), t))

    # Unexplained stock losses (labelled) in the last 60 days.
    for _ in range(max(4, n_products // 15)):
        b, p = int(rng.integers(nB)), int(rng.integers(nP))
        t = int(rng.integers(nT - 60, nT - 1))
        mu = max(units[b, p].mean(), 0.5)
        qty = float(np.ceil(mu * rng.uniform(8, 20)))
        adj_rows.append({"date": dates[t].date(), "branch_code": BRANCHES[b][0], "sku": products.at[p, "sku"], "quantity": -qty})
        labels.append({"branch": BRANCHES[b][0], "sku": products.at[p, "sku"], "date": dates[t].date(), "type": "unexplained_stock_loss"})

    sales = pd.DataFrame(sales_rows, columns=["t", "branch_code", "sku", "quantity", "unit_price"])
    sales["date"] = dates[sales["t"]].date
    # Group lines into invoices (1-4 lines per invoice, per branch-day).
    sales = sales.sample(frac=1.0, random_state=seed).sort_values(["branch_code", "t"], kind="stable").reset_index(drop=True)
    inv_sizes = rng.integers(1, 5, size=len(sales))
    inv_id = np.cumsum(
        np.r_[1, (np.diff(sales["t"].to_numpy()) != 0) | (sales["branch_code"].to_numpy()[1:] != sales["branch_code"].to_numpy()[:-1])]
    )
    counter = np.zeros(len(sales), dtype=int)
    running, last_group, current = 0, None, 0
    for i, g in enumerate(inv_id):
        if g != last_group:
            last_group, running, current = g, 0, 1
        elif running >= inv_sizes[i]:
            current += 1
            running = 0
        running += 1
        counter[i] = current
    sales["invoice_number"] = [
        f"{bc}-{d:%Y%m%d}-{c:04d}" for bc, d, c in zip(sales["branch_code"], pd.to_datetime(sales["date"]), counter, strict=True)
    ]
    sales["transaction_type"] = "sale"
    # Customer returns (~0.6% of lines), booked a few days later as separate credit notes.
    ret = sales.sample(frac=0.006, random_state=seed + 1).copy()
    ret["quantity"] = -np.maximum(1, np.floor(ret["quantity"] * rng.uniform(0.2, 1.0, len(ret))))
    ret["date"] = (pd.to_datetime(ret["date"]) + pd.to_timedelta(rng.integers(1, 6, len(ret)), unit="D")).dt.date
    ret = ret[pd.to_datetime(ret["date"]) <= pd.Timestamp(end)]
    ret["invoice_number"] = "CN-" + ret["invoice_number"]
    ret["transaction_type"] = "return"
    sales = pd.concat([sales, ret], ignore_index=True)
    sales["customer_reference"] = ""
    sales = sales[["invoice_number", "date", "branch_code", "sku", "quantity", "unit_price", "transaction_type", "customer_reference"]]

    return SyntheticDataset(
        branches=branches,
        suppliers=suppliers,
        products=products[
            [
                "sku",
                "name",
                "category",
                "brand",
                "unit",
                "selling_price",
                "unit_cost",
                "lead_time_days",
                "minimum_order_qty",
                "pack_size",
                "supplier_code",
                "size",
                "colour",
                "grade",
            ]
        ],
        opening=pd.DataFrame(opening_rows),
        sales=sales,
        purchases=pd.DataFrame(purchase_rows),
        adjustments=pd.DataFrame(adj_rows),
        labels=pd.DataFrame(labels),
        start=start,
        end=end,
    )
