"""Replenishment decision engine (decision science, not another black-box model).

    ROP = mu_L + SS
    SS  = z * sqrt(L * sigma_d^2 + mu_d^2 * sigma_L^2)        (approximately normal demand)
    Q   = max(0, ROP + D - IP)                                  (rounded up to MOQ / pack size)

* mu_d    expected daily demand (from the forecast), sigma_d its standard deviation
* L       supplier lead time (days), sigma_L lead-time standard deviation
* D       demand during the coverage (review) period
* IP      inventory position = on hand + confirmed inbound - committed

Intermittent items (ADI > 1.32) do not follow a normal distribution, so their reorder point
is the service-level quantile of a bootstrap simulation of lead-time demand.

Every recommendation stores its inputs so the owner can see exactly why it was made.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass

import numpy as np
from scipy.stats import norm

INTERMITTENT_ADI = 1.32


@dataclass
class SeriesInputs:
    branch_id: object
    product_id: object
    sku: str
    on_hand: float
    inbound: float
    mu_d: float
    sigma_d: float
    lead_time: float
    sigma_lead_time: float
    unit_cost: float
    moq: float
    pack_size: float
    adi: float
    history: np.ndarray  # recent daily demand (for bootstrap)
    stockout_probability: float = 0.0


@dataclass
class Plan:
    branch_id: object
    product_id: object
    sku: str
    method: str
    service_level: float
    z: float
    mu_d: float
    sigma_d: float
    lead_time: float
    sigma_lead_time: float
    lead_time_demand: float
    safety_stock: float
    reorder_point: float
    coverage_days: int
    coverage_demand: float
    inventory_position: float
    on_hand: float
    inbound: float
    raw_quantity: float
    order_quantity: float
    moq: float
    pack_size: float
    days_until_reorder: float
    needs_order: bool
    estimated_cost: float
    priority: float
    unit_cost: float = 0.0

    def inputs(self) -> dict:
        d = asdict(self)
        d.pop("branch_id")
        d.pop("product_id")
        return {k: (round(v, 3) if isinstance(v, float) else v) for k, v in d.items()}


def round_order(q: float, moq: float, pack: float) -> float:
    if q <= 0:
        return 0.0
    q = max(q, moq or 0.0)
    if pack and pack > 0:
        q = math.ceil(q / pack - 1e-9) * pack
    return float(math.ceil(q - 1e-9)) if not pack else float(q)


def bootstrap_lead_time_demand(
    history: np.ndarray, lead_time: float, sigma_lt: float, service: float, rng: np.random.Generator, n: int = 4000
) -> tuple[float, float]:
    if len(history) == 0 or history.sum() == 0:
        return 0.0, 0.0
    lts = np.clip(np.rint(rng.normal(lead_time, sigma_lt, n)), 1, None).astype(int)
    max_lt = int(lts.max())
    draws = rng.choice(history, size=(n, max_lt), replace=True)
    mask = np.arange(max_lt)[None, :] < lts[:, None]
    totals = (draws * mask).sum(axis=1)
    return float(totals.mean()), float(np.quantile(totals, service))


def plan_series(s: SeriesInputs, service_level: float, coverage_days: int, review_days: int, rng: np.random.Generator) -> Plan:
    z = float(norm.ppf(service_level))
    L = max(s.lead_time, 1.0)
    mu_L = s.mu_d * L
    if s.adi > INTERMITTENT_ADI and len(s.history) >= 28:
        method = "bootstrap_intermittent"
        mean_L, rop = bootstrap_lead_time_demand(s.history, L, s.sigma_lead_time, service_level, rng)
        mu_L = max(mu_L, mean_L)
        rop = max(rop, mu_L)
        ss = rop - mu_L
    else:
        method = "normal_approximation"
        ss = z * math.sqrt(L * s.sigma_d**2 + s.mu_d**2 * s.sigma_lead_time**2)
        rop = mu_L + ss
    ip = s.on_hand + s.inbound
    D = s.mu_d * coverage_days
    raw_q = max(0.0, rop + D - ip)
    days_until = (ip - rop) / s.mu_d if s.mu_d > 0 else float("inf")
    needs = raw_q > 0 and days_until <= review_days and s.mu_d > 0
    q = round_order(raw_q, s.moq, s.pack_size) if needs else 0.0
    urgency = 1.0 / (1.0 + max(days_until, 0.0))
    priority = round(float((0.6 * s.stockout_probability + 0.4 * urgency) * (1 + math.log1p(s.mu_d * s.unit_cost))), 4)
    return Plan(
        s.branch_id,
        s.product_id,
        s.sku,
        method,
        service_level,
        z,
        s.mu_d,
        s.sigma_d,
        L,
        s.sigma_lead_time,
        mu_L,
        ss,
        rop,
        coverage_days,
        D,
        ip,
        s.on_hand,
        s.inbound,
        raw_q,
        q,
        s.moq,
        s.pack_size,
        days_until if math.isfinite(days_until) else 9999.0,
        needs,
        q * s.unit_cost,
        priority,
        s.unit_cost,
    )


@dataclass
class Transfer:
    product_id: object
    sku: str
    from_branch: object
    to_branch: object
    quantity: float
    donor_surplus: float
    receiver_gap: float


def suggest_transfers(plans: list[Plan], min_qty: float = 1.0) -> list[Transfer]:
    """Move surplus stock between branches before buying more (cheaper, faster)."""
    by_product: dict[object, list[Plan]] = {}
    for p in plans:
        by_product.setdefault(p.product_id, []).append(p)
    transfers: list[Transfer] = []
    for pid, group in by_product.items():
        donors = []
        for p in group:
            surplus = p.inventory_position - (p.reorder_point + p.coverage_demand)
            if surplus > 0 and p.on_hand > 0:
                donors.append([p, min(surplus, p.on_hand)])
        receivers = sorted([p for p in group if p.needs_order], key=lambda p: -p.priority)
        for r in receivers:
            gap = r.reorder_point + r.coverage_demand - r.inventory_position
            for d in sorted(donors, key=lambda x: -x[1]):
                if gap < min_qty or d[1] < min_qty:
                    continue
                qty = min(math.ceil(gap - 1e-9), math.floor(d[1]))
                if r.pack_size and r.pack_size > 1:
                    qty = math.floor(qty / r.pack_size) * r.pack_size
                if qty < min_qty:
                    continue
                transfers.append(Transfer(pid, r.sku, d[0].branch_id, r.branch_id, float(qty), round(d[1], 2), round(gap, 2)))
                d[1] -= qty
                gap -= qty
                r.inventory_position += qty
                r.raw_quantity = max(0.0, r.raw_quantity - qty)
                r.order_quantity = round_order(r.raw_quantity, r.moq, r.pack_size) if r.raw_quantity > 0 else 0.0
                r.estimated_cost = r.order_quantity * r.unit_cost
                r.needs_order = r.order_quantity > 0
    return transfers


def apply_budget(plans: list[Plan], budget: float | None) -> list[Plan]:
    """Greedy budget allocation by priority (highest risk & value first)."""
    if budget is None:
        return plans
    spent = 0.0
    for p in sorted([p for p in plans if p.needs_order], key=lambda p: -p.priority):
        if spent + p.estimated_cost > budget:
            p.needs_order = False
            p.order_quantity = 0.0
            continue
        spent += p.estimated_cost
    return plans


def explain(p: Plan, unit: str = "units") -> str:
    return (
        f"Inventory position is {p.inventory_position:g} {unit} (on hand {p.on_hand:g} + inbound {p.inbound:g}). "
        f"Expected demand is {p.mu_d:.2f}/day; over the {p.lead_time:g}-day lead time that is {p.lead_time_demand:.1f}, "
        f"plus {p.safety_stock:.1f} safety stock for a {p.service_level:.0%} service level, giving a reorder point of "
        f"{p.reorder_point:.1f}. To cover the next {p.coverage_days} days, order {p.order_quantity:g} {unit}"
        + (f" (rounded for MOQ {p.moq:g} / pack {p.pack_size:g})" if (p.moq or (p.pack_size and p.pack_size > 1)) else "")
        + "."
    )
