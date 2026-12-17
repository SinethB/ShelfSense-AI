import math
from datetime import date

import numpy as np
import pandas as pd
import pytest

from app.ml.anomaly_detection.detector import benchmark, detect_demand_anomalies
from app.ml.calendar import is_holiday, poya_days
from app.ml.data import build_panel, intermittency
from app.ml.evaluation.metrics import forecast_metrics
from app.ml.forecasting.baselines import croston_sba, moving_average, seasonal_naive
from app.ml.optimization.replenishment import SeriesInputs, plan_series, round_order, suggest_transfers
from app.ml.segmentation.segmenter import product_features, segment_products
from app.ml.stockout.model import analytic_probability


def test_poya_calendar():
    for y in (2025, 2026, 2027):
        assert 12 <= len(poya_days(y)) <= 13
    assert is_holiday(date(2026, 2, 4)) and is_holiday(date(2026, 4, 14))
    # Vesak 2025 (full moon) was 12 May 2025; the astronomical estimate should be within a day.
    assert any(abs((d - date(2025, 5, 12)).days) <= 1 for d in poya_days(2025))


def test_panel_marks_censored_demand():
    sales = pd.DataFrame({"branch_id": "B", "product_id": "P", "date": pd.to_datetime(["2026-01-02", "2026-01-03"]), "qty": [6.0, 4.0]})
    moves = pd.DataFrame(
        {
            "branch_id": "B",
            "product_id": "P",
            "date": pd.to_datetime(["2026-01-01", "2026-01-02", "2026-01-03"]),
            "delta": [10.0, -6.0, -4.0],
        }
    )
    panel = build_panel(sales, moves, end=pd.Timestamp("2026-01-06"))
    assert panel["stock_eod"].tolist() == [10, 4, 0, 0, 0, 0]
    # Out of stock from 4 Jan: zero sales are censored, not zero demand.
    assert panel["censored"].tolist() == [False, False, False, True, True, True]


def test_baselines_and_metrics():
    hist = np.tile(np.array([1, 2, 3, 4, 5, 6, 7], float), (2, 4))
    assert seasonal_naive(hist, 10)[0, :7].tolist() == [1, 2, 3, 4, 5, 6, 7]
    assert np.allclose(moving_average(hist, 3), 4.0)
    sparse = np.array([[0, 0, 4, 0, 0, 0, 4, 0, 0, 4.0] * 5])
    assert 0.8 < croston_sba(sparse, 1)[0, 0] < 1.6  # ~ 4 units every 3-4 days
    m = forecast_metrics(np.array([10, 0, 10.0]), np.array([8, 1, 12.0]))
    assert m["wape"] == pytest.approx(5 / 20) and m["bias"] == pytest.approx(1 / 20)
    assert intermittency(np.array([0, 0, 5, 0, 5.0]))[0] == pytest.approx(2.5)


def test_safety_stock_formula_matches_blueprint():
    s = SeriesInputs(
        "B",
        "P",
        "SKU",
        on_hand=40,
        inbound=10,
        mu_d=10,
        sigma_d=4,
        lead_time=9,
        sigma_lead_time=2,
        unit_cost=100,
        moq=0,
        pack_size=0,
        adi=1.0,
        history=np.ones(60),
    )
    p = plan_series(s, service_level=0.95, coverage_days=14, review_days=7, rng=np.random.default_rng(0))
    z = 1.6448536
    ss = z * math.sqrt(9 * 4**2 + 10**2 * 2**2)
    assert p.safety_stock == pytest.approx(ss, rel=1e-5)
    assert p.reorder_point == pytest.approx(90 + ss, rel=1e-5)
    assert p.raw_quantity == pytest.approx(90 + ss + 140 - 50, rel=1e-5)  # Q = ROP + D - IP
    assert p.needs_order and p.order_quantity == math.ceil(p.raw_quantity)


def test_order_rounding_respects_moq_and_pack():
    assert round_order(7, moq=20, pack=0) == 20
    assert round_order(33, moq=20, pack=12) == 36
    assert round_order(0, moq=20, pack=12) == 0


def test_no_order_when_well_stocked_and_transfers_first():
    rng = np.random.default_rng(0)
    base = dict(sku="S", sigma_d=1, lead_time=7, sigma_lead_time=1, unit_cost=10, moq=0, pack_size=0, adi=1.0, history=np.ones(60))
    rich = plan_series(SeriesInputs("A", "P", on_hand=500, inbound=0, mu_d=5, **base), 0.95, 14, 7, rng)
    poor = plan_series(SeriesInputs("B", "P", on_hand=5, inbound=0, mu_d=5, **base), 0.95, 14, 7, rng)
    assert not rich.needs_order and poor.needs_order
    tr = suggest_transfers([rich, poor])
    assert len(tr) == 1 and tr[0].from_branch == "A" and tr[0].to_branch == "B"
    assert not poor.needs_order  # transfer covers the gap, no purchase needed


def test_intermittent_items_use_bootstrap():
    hist = np.zeros(120)
    hist[::10] = 20
    s = SeriesInputs(
        "B",
        "P",
        "S",
        on_hand=0,
        inbound=0,
        mu_d=2,
        sigma_d=6,
        lead_time=10,
        sigma_lead_time=2,
        unit_cost=1,
        moq=0,
        pack_size=0,
        adi=10,
        history=hist,
    )
    p = plan_series(s, 0.95, 14, 7, np.random.default_rng(1))
    assert p.method == "bootstrap_intermittent" and p.reorder_point >= 20


def test_analytic_stockout_probability_monotonic():
    p = analytic_probability(np.array([0, 5, 20, 100.0]), np.full(4, 2.0), np.full(4, 1.0), 7)
    assert p[0] == 1.0 and p[1] > p[2] > p[3]


def _panel_with_spike(spike_day: int = 150) -> pd.DataFrame:
    rng = np.random.default_rng(0)
    dates = pd.date_range("2026-01-01", periods=200)
    weekly = np.where(dates.dayofweek == 5, 20, 8)  # busy Saturdays are normal
    sales = rng.poisson(weekly).astype(float)
    sales[spike_day] = 120
    df = pd.DataFrame({"branch_id": "B", "product_id": "P", "date": dates, "sales": sales})
    df["demand"] = df["sales"]
    df["stock_eod"] = 1000.0
    df["censored"] = False
    return df


def test_anomaly_detector_finds_spike_but_not_weekly_peaks():
    out = detect_demand_anomalies(_panel_with_spike())
    spikes = out[out["anomaly_type"] == "demand_spike"]
    assert len(spikes) == 1 and spikes.iloc[0]["date"] == pd.Timestamp("2026-01-01") + pd.Timedelta(days=150)


def test_detector_benchmark_runs():
    rng = np.random.default_rng(1)
    X = rng.normal(size=(500, 2))
    X[:5] += 8
    labels = np.zeros(500)
    labels[:5] = 1
    res = benchmark(X, labels, contamination=0.01)
    assert res["isolation_forest"]["precision_at_k"] >= 0.8


def test_segmentation_is_interpretable_and_reproducible():
    from app.ml.synthetic import generate

    ds = generate(n_products=40, days=300, seed=5)
    s = ds.sales[ds.sales["quantity"] > 0].rename(columns={"branch_code": "branch_id", "sku": "product_id", "quantity": "qty"})
    moves = pd.concat(
        [
            ds.opening.rename(columns={"branch_code": "branch_id", "sku": "product_id", "quantity": "delta"}),
            ds.sales.assign(delta=-ds.sales["quantity"]).rename(columns={"branch_code": "branch_id", "sku": "product_id"})[
                ["branch_id", "product_id", "date", "delta"]
            ],
        ]
    )
    panel = build_panel(s[["branch_id", "product_id", "date", "qty"]], moves)
    prods = ds.products.rename(columns={"sku": "product_id", "selling_price": "price", "unit_cost": "cost"})
    f = product_features(panel, prods)
    a, _meta = segment_products(f)
    b, _ = segment_products(f)
    assert (a["segment"] == b["segment"]).all()
    assert set(a["segment"]) <= {
        "Fast movers",
        "Consistent sellers",
        "Seasonal products",
        "Slow movers",
        "Dormant products",
        "Volatile products",
    }
    assert a["rationale"].str.contains("Sells on").all()
