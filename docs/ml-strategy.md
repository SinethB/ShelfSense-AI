# ML strategy and measured results

The rule throughout: a model ships only if it beats a simple baseline on data it has not seen,
and the product only claims what the backtests show. Every model run stores its metrics in
`model_runs.metrics`. The Models page and `GET /api/v1/ml/runs/{id}` show them.

## Results on the synthetic demo dataset

These numbers come from one pipeline run on the seeded demo business: 120 products × 3
branches (360 series), 480 days of history, as of 2026-12-16, generator seed 7. The data is
synthetic, so it says how the pipeline behaves on realistic patterns. It does not predict accuracy
on a real retailer's data. Re-run the pipeline on real history before trusting any of it there.

### Demand forecasting

Method: rolling-origin backtest with 28-day horizons, always training on the past and scoring on the
following weeks (never random splits). WAPE and MASE are pooled over all series and folds. Lower is
better.

| Model | WAPE | MASE | MAE | Bias |
| --- | --- | --- | --- | --- |
| **LightGBM (global, Tweedie)** | **0.911** | 0.824 | **3.93** | −0.015 |
| Moving average (28 d), best baseline | 0.939 | **0.814** | 4.05 | −0.007 |
| Exponential smoothing | 0.943 | 0.817 | 4.06 | +0.002 |
| Croston SBA | 0.951 | 0.840 | 4.10 | −0.019 |
| Seasonal naive (7 d) | 1.117 | 0.942 | 4.82 | −0.010 |

How to read this honestly:

- LightGBM is the champion on WAPE and MAE, but the margin is small: about 3% relative on WAPE. On
  MASE the moving average is slightly better.
- A WAPE near 0.9 means daily errors are about as large as daily volume. That is normal for
  intermittent SKU × branch × day demand, where 304 of the 360 series are intermittent
  (ADI > 1.32). It is why ordering decisions use totals over the lead time and review period, which
  are much more stable than single days, plus explicit safety stock.
- Champion selection is automatic per run. If LightGBM stops beating the best baseline, the
  baseline is used.

Prediction intervals (P10 to P90, nominally 80%):

| Check | Measured coverage |
| --- | --- |
| Daily P10–P90 from the quantile models | 0.77 |
| 7-day total interval, before calibration | 0.63 |
| Calibration scale applied to total-interval width | ×1.35 |

Daily intervals are close to nominal. Multi-day totals assumed independent days and came out too
narrow, so their width is scaled by a factor fitted on backtest residuals (×1.35 in this run).

Explanations: SHAP values from LightGBM are turned into plain phrases on the forecast detail page,
for example "recent 30-day average sales". The 30-day rolling mean carries about 74% of total
feature importance. Calendar effects (Sri Lankan public and Poya holidays, monsoon, Avurudu season)
are features, but they contribute little on this data.

### Stockout risk (7-day horizon)

Labels come from actual ledger history: from an in-stock day, did stock hit zero within the next
7 days? The model is trained on earlier days (32,395 rows) and tested on a later slice (9,891 rows,
214 stockouts, about a 2.2% base rate). Probabilities are Platt-calibrated, and the threshold
minimises cost-weighted errors, where a missed stockout costs more than a false alarm.

| Model | PR-AUC | Precision | Recall | Brier | Cost-weighted errors |
| --- | --- | --- | --- | --- | --- |
| **LightGBM classifier** | **0.207** | **0.17** | 0.51 | **0.019** | **1,051** |
| Logistic regression baseline | 0.082 | 0.11 | 0.24 | 0.021 | 1,237 |
| Analytic (normal demand vs stock) | 0.093 | 0.08 | 0.72 | 0.073 | 2,007 |

The GBM roughly doubles PR-AUC over both baselines and catches about half of the stockouts. About
5 in 6 of its alerts are still false alarms. The UI presents these as a risk ranking to review, not
as certainties.

### Anomaly detection

Demand anomalies are detected on seasonally adjusted residuals. A robust median/MAD z-score and an
Isolation Forest vote. Ledger checks look for stock that disappears without matching sales. The
generator injects labelled anomalies, so this can be scored.

| Check (latest 60-day detection window) | Result |
| --- | --- |
| Unexplained stock losses | 8 of 8 injected losses found, 0 false flags |
| Demand spikes | 9 flagged, 4 match an injected spike (±1 day); 4 of the 9 injected spikes found |

The 5 unmatched spike flags fall on unusually high days in the generator's normal process (for
example bulk contractor purchases). They are not injected, so they count as false positives here,
even though a manager might want to see them. Spike detection is useful as a "look at this" list.
It is not a reliable alarm.

### Segmentation

HDBSCAN over eight behavioural features (frequency, demand interval, variability, seasonality,
recency, turnover, revenue share and daily demand) found 4 clusters and 35 noise points. Clusters
are named from their measured medians. A product keeps its cluster's name only if its own figures
fit that name; otherwise it is labelled from its own figures. In this run, 38% of products agreed
with their cluster's name. That shows the clusters are loose, so each product's label explains
itself ("Sells on 41% of days…").

Distribution: Volatile 44, Consistent 38, Fast movers 29, Seasonal 6, Slow 2, Dormant 1.

### Replenishment

This part is decision science, not a model:

- reorder point `ROP = μ_L + SS`;
- safety stock `SS = z·√(L·σ_d² + μ_d²·σ_L²)` at a 95% service level;
- order quantity `Q = max(0, ROP + D − IP)`, rounded up to MOQ and pack size.

Intermittent items use a bootstrap simulation of lead-time demand instead of the normal
approximation. Surplus stock at one branch is proposed as a transfer before any purchase. An
optional budget ranks orders by risk-weighted value. This run proposed 227 reorders and 38
transfers. Every recommendation stores its inputs, and nothing is ordered until a manager approves
it.

### Monitoring

| Signal | Value | Status |
| --- | --- | --- |
| Data drift (PSI of series demand, last 30 d vs prior 90 d) | 0.044 | stable (< 0.1) |
| Prediction drift (forecast daily mean / recent actual) | 1.10 | ok |

## Grounded assistant

The assistant classifies the question, runs fixed database tools (sales summary, stock value change,
stockout risks, reorders, anomalies and others) and builds an answer from that evidence with a
template. If an OpenAI-compatible LLM is configured, it may reword the answer. Every number in the
reworded text must appear in the evidence, otherwise the template answer is used. Only aggregated
business figures go to the LLM, never customer details. Each answer is returned with its evidence
table.

## Reproducing

```bash
cd backend && python -m scripts.seed_demo
```

This seeds the demo business, runs the pipeline and writes `data/generated/` (including
`injected_anomalies.csv`). The run's metrics are on the Models page. The unit tests in
`backend/tests/test_ml.py` check the formulas and the detectors on small known cases.
