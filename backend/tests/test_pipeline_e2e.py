"""End-to-end: synthetic data -> ETL -> models -> API -> assistant (MVP acceptance criteria)."""

import re

import pytest

from app.ml.synthetic import generate

pytestmark = pytest.mark.slow


def _csv(df):
    return df.to_csv(index=False).encode()


@pytest.fixture
def seeded(owner):
    ds = generate(n_products=30, days=260, seed=11)
    owner.post("/api/v1/branches", json={"code": "GLE", "name": "Galle"})
    for kind, df, name in (
        ("suppliers", ds.suppliers, "s.csv"),
        ("products", ds.products, "p.csv"),
        ("inventory_snapshots", ds.opening, "o.csv"),
        ("purchases", ds.purchases, "po.csv"),
        ("sales", ds.sales, "sales.csv"),
    ):
        r = owner.upload(kind, name, _csv(df))
        assert r.status_code == 201, r.text
        assert r.json()["rejected_rows"] == 0, (kind, r.json())
    return owner, ds


def test_full_pipeline(seeded):
    owner, _ = seeded
    r = owner.post("/api/v1/ml/forecast/run", json={})
    assert r.status_code == 202
    run = owner.get(f"/api/v1/ml/runs/{r.json()['id']}").json()
    assert run["run_status"] == "succeeded", run.get("error")  # TestClient runs background tasks synchronously
    m = run["metrics"]

    # Forecasting: backtested against baselines; champion must be competitive with the best baseline.
    bt = m["forecast_backtest"]["summary"]
    best_baseline = min(v["wape"] for k, v in bt.items() if k != "lightgbm")
    assert bt["lightgbm"]["wape"] <= best_baseline * 1.1

    fc = owner.get("/api/v1/ml/forecast").json()
    assert fc["total"] > 0
    row = fc["items"][0]
    assert row["d7"] <= row["d14"] <= row["d30"] and row["d30_p10"] <= row["d30"] <= row["d30_p90"]
    detail = owner.get(f"/api/v1/ml/forecast/{row['product_id']}/{row['branch_id']}").json()
    assert len(detail["forecast"]) == 30 and all(p["p10"] <= p["p50"] <= p["p90"] for p in detail["forecast"])
    assert detail["explanation"]["summary"]

    # Recommendations respect constraints and carry their inputs.
    recs = owner.get("/api/v1/recommendations", params={"rec_type": "reorder"}).json()["items"]
    assert recs
    for rec in recs:
        i = rec["inputs"]
        assert rec["suggested_quantity"] >= i["moq"] - 1e-9
        if i["pack_size"]:
            assert abs(rec["suggested_quantity"] / i["pack_size"] - round(rec["suggested_quantity"] / i["pack_size"])) < 1e-6
        assert rec["reorder_point"] == pytest.approx(i["lead_time_demand"] + i["safety_stock"], rel=1e-3)
    approved = owner.post(f"/api/v1/recommendations/{recs[0]['id']}/approve", json={"note": "ok"})
    assert approved.status_code == 200 and approved.json()["status"] == "approved"
    assert owner.post(f"/api/v1/recommendations/{recs[0]['id']}/approve", json={}).status_code == 409

    assert owner.get("/api/v1/ml/stockout-risk").json()
    assert owner.get("/api/v1/ml/segments").json()
    assert owner.get("/api/v1/ml/registry").json()[0]["deployment_status"] == "deployed"
    dash = owner.get("/api/v1/dashboard/summary").json()
    assert {k["key"] for k in dash["kpis"]} >= {"sales", "stock_value", "turnover", "stockout_risk"}
    assert dash["sales_trend"] and dash["branches"]
    assert owner.get("/api/v1/notifications").json()


def test_assistant_answers_from_evidence(seeded):
    owner, _ = seeded
    r = owner.post("/api/v1/ml/forecast/run", json={})
    assert r.status_code == 202
    for q in (
        "Which products are likely to run out?",
        "What should I reorder?",
        "Why is my inventory value increasing?",
        "Give me this week's business summary",
        "What is safety stock?",
    ):
        res = owner.post("/api/v1/assistant/chat", json={"message": q})
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["generated_by"] == "template" and body["evidence"]
        # Every number in the answer is present in the tool evidence (no fabricated figures).
        evidence_text = str(body["evidence"])
        ev = [float(n.replace(",", "")) for n in re.findall(r"\d[\d,]*\.?\d*", evidence_text)]
        for n in re.findall(r"\d[\d,]*\.?\d*", body["answer"]):
            v = float(n.replace(",", "").rstrip("."))
            ok = (
                v in (7, 14, 30, 95)
                or v < 1
                or any(abs(v - e) <= 1 for e in ev)  # same figure (rounded)
                or any(abs(v / 100 - e) <= 0.006 for e in ev)
            )  # a probability shown as a percentage
            assert ok, (q, n)


def test_pipeline_requires_data(owner):
    r = owner.post("/api/v1/ml/forecast/run", json={})
    run = owner.get(f"/api/v1/ml/runs/{r.json()['id']}").json()
    assert run["run_status"] == "failed" and "Import data first" in run["error"]


def test_rate_limit_on_ml(owner, monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "rate_limit_ml_per_hour", 2)
    codes = [owner.post("/api/v1/ml/forecast/run", json={}).status_code for _ in range(3)]
    assert codes[-1] == 429
