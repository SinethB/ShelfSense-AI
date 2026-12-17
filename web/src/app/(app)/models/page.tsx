"use client";

import clsx from "clsx";
import { Play } from "lucide-react";
import { useState } from "react";
import { useCan, useCurrency } from "@/components/session";
import { Badge, Button, Empty, ErrorNote, Loading, PageHeader, Panel, Table, Td, Th, useToast } from "@/components/ui";
import { ApiError, apiSend, useApi } from "@/lib/api";
import { dateTime, money, pct, qty } from "@/lib/format";
import type { ModelRun } from "@/lib/types";

type Scores = { mae: number; rmse: number; wape: number; bias: number; mase: number };
type Classifier = { pr_auc: number; precision: number; recall: number; f1: number; brier: number; threshold: number; positives: number; n: number };

const MODEL_NAMES: Record<string, string> = {
  lightgbm: "Gradient-boosted model (LightGBM)",
  seasonal_naive: "Same day last week",
  moving_average: "28-day average",
  exponential_smoothing: "Exponential smoothing",
  croston_sba: "Croston (for occasional sellers)",
};

const STATUS_TONE = { queued: "neutral", running: "info", succeeded: "healthy", failed: "critical" } as const;

function Metric({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <div className="border-l border-grout-soft px-4 py-3 first:border-l-0">
      <p className="text-[13px] text-ink-soft">{label}</p>
      <p className="cond num mt-1 text-[28px] leading-none font-[720]">{value}</p>
      {note && <p className="mt-1.5 max-w-[30ch] text-[12.5px] text-ink-faint">{note}</p>}
    </div>
  );
}

function RunDetail({ run, currency }: { run: ModelRun; currency: string }) {
  const m = (run.metrics ?? {}) as Record<string, unknown>;
  const fb = m.forecast_backtest as
    | {
        summary: Record<string, Scores>;
        champion: string;
        best_baseline: string;
        folds: unknown[];
        lgbm_daily_p10_p90_coverage?: number;
        lgbm_7day_total_p10_p90_coverage?: number;
        total_interval_scale?: number;
      }
    | undefined;
  const so = m.stockout_model as { selected: string; gbm?: Classifier; analytic?: Classifier; logistic_baseline?: Classifier; test_rows?: number } | undefined;
  const mon = m.monitoring as
    { data_drift_psi?: number; data_drift_status?: string; prediction_drift_ratio?: number; prediction_drift_status?: string } | undefined;
  const rep = m.replenishment as { reorders?: number; transfers?: number; working_capital_required?: number; service_level?: number } | undefined;

  if (run.run_status === "failed") return <ErrorNote error={new Error(run.error ?? "The run failed.")} />;
  if (!fb) return <p className="text-sm text-ink-soft">This run has no evaluation results yet.</p>;

  const models = Object.entries(fb.summary).sort((a, b) => a[1].wape - b[1].wape);
  const champ = fb.summary[fb.champion];
  const base = fb.summary[fb.best_baseline];
  const gain = champ && base ? (base.wape - champ.wape) / base.wape : null;

  return (
    <div className="flex flex-col gap-6">
      <Panel title="How accurate the demand forecast has been">
        <p className="mb-4 max-w-[72ch] text-[14px] text-ink-soft">
          Tested by pretending it was an earlier date, forecasting the next {String((fb.folds[0] as { horizon?: number } | undefined)?.horizon ?? 28)} days, and
          comparing against what actually sold. Repeated for {fb.folds.length} different start dates. Daily sales of one product at one branch are noisy, so
          errors per day are large even for a good model.
        </p>
        <div className="mb-5 grid border-y border-grout sm:grid-cols-3">
          <Metric
            label="Model in use"
            value={fb.champion === "lightgbm" ? "LightGBM" : (MODEL_NAMES[fb.champion] ?? fb.champion)}
            note={
              gain !== null && fb.champion !== fb.best_baseline
                ? `${pct(gain)} lower error than the best simple method (${MODEL_NAMES[fb.best_baseline] ?? fb.best_baseline})`
                : "A simple method did as well as the machine-learning model, so it is used."
            }
          />
          <Metric
            label="Daily range coverage"
            value={pct(fb.lgbm_daily_p10_p90_coverage ?? null)}
            note="Share of days where actual sales fell inside the forecast range. Aim: 80%."
          />
          <Metric
            label="Weekly total range coverage"
            value={pct(fb.lgbm_7day_total_p10_p90_coverage ?? null)}
            note={
              fb.total_interval_scale ? `Before widening. Weekly ranges are now widened ${qty(fb.total_interval_scale, 2)}× to correct for this.` : undefined
            }
          />
        </div>
        <Table caption="Forecast accuracy by method">
          <thead>
            <tr>
              <Th>Method</Th>
              <Th align="right">WAPE</Th>
              <Th align="right">MAE</Th>
              <Th align="right">RMSE</Th>
              <Th align="right">MASE</Th>
              <Th align="right">Bias</Th>
            </tr>
          </thead>
          <tbody>
            {models.map(([name, s]) => (
              <tr key={name} className={clsx(name === fb.champion && "bg-cobalt-pale/40")}>
                <Td className="font-medium">
                  {MODEL_NAMES[name] ?? name}
                  {name === fb.champion && (
                    <Badge tone="info" className="ml-2">
                      In use
                    </Badge>
                  )}
                </Td>
                <Td align="right">{pct(s.wape, 1)}</Td>
                <Td align="right">{qty(s.mae, 2)}</Td>
                <Td align="right">{qty(s.rmse, 2)}</Td>
                <Td align="right">{qty(s.mase, 3)}</Td>
                <Td align="right">{qty(s.bias, 3)}</Td>
              </tr>
            ))}
          </tbody>
        </Table>
        <p className="mt-3 text-[12.5px] text-ink-faint">
          WAPE: total absolute error as a share of total units sold (lower is better). MASE below 1 beats a naive forecast. Bias near 0 means it neither over-
          nor under-forecasts.
        </p>
      </Panel>

      {so && (
        <Panel title="How well run-out warnings work">
          <p className="mb-4 max-w-[72ch] text-[14px] text-ink-soft">
            Checked on {qty(so.test_rows ?? 0)} past product-branch-days the model had not seen. A missed run-out is treated as five times worse than a false
            alarm when choosing the warning threshold.
          </p>
          <Table caption="Stockout model comparison">
            <thead>
              <tr>
                <Th>Approach</Th>
                <Th align="right">PR-AUC</Th>
                <Th align="right">Warnings that came true</Th>
                <Th align="right">Run-outs caught</Th>
                <Th align="right">F1</Th>
                <Th align="right">Brier</Th>
              </tr>
            </thead>
            <tbody>
              {(
                [
                  ["gbm", "Gradient-boosted model"],
                  ["logistic_baseline", "Logistic regression baseline"],
                  ["analytic", "Days-of-cover rule"],
                ] as const
              ).map(([key, label]) => {
                const c = so[key];
                if (!c) return null;
                return (
                  <tr key={key} className={clsx(so.selected === key && "bg-cobalt-pale/40")}>
                    <Td className="font-medium">
                      {label}
                      {so.selected === key && (
                        <Badge tone="info" className="ml-2">
                          In use
                        </Badge>
                      )}
                    </Td>
                    <Td align="right">{qty(c.pr_auc, 3)}</Td>
                    <Td align="right">{pct(c.precision)}</Td>
                    <Td align="right">{pct(c.recall)}</Td>
                    <Td align="right">{qty(c.f1, 3)}</Td>
                    <Td align="right">{qty(c.brier, 3)}</Td>
                  </tr>
                );
              })}
            </tbody>
          </Table>
        </Panel>
      )}

      <div className="grid gap-6 lg:grid-cols-2">
        {mon && (
          <Panel title="Is the data changing?">
            <div className="grid grid-cols-2 border-y border-grout">
              <Metric
                label="Sales pattern drift (PSI)"
                value={qty(mon.data_drift_psi ?? null, 3)}
                note={mon.data_drift_status === "stable" ? "Stable. Above 0.2 would mean retraining is needed." : `Status: ${mon.data_drift_status}`}
              />
              <Metric
                label="Forecast vs recent sales"
                value={`${qty(mon.prediction_drift_ratio ?? null, 2)}×`}
                note={mon.prediction_drift_status === "ok" ? "Forecasts are in line with recent demand." : `Status: ${mon.prediction_drift_status}`}
              />
            </div>
          </Panel>
        )}
        {rep && (
          <Panel title="Replenishment plan from this run">
            <div className="grid grid-cols-2 border-y border-grout">
              <Metric
                label="Purchase suggestions"
                value={qty(rep.reorders ?? 0)}
                note={`Target: ${pct(rep.service_level ?? null)} of demand served from stock`}
              />
              <Metric
                label="Cash needed"
                value={money(rep.working_capital_required ?? null, currency)}
                note={`${qty(rep.transfers ?? 0)} transfers between branches suggested as well`}
              />
            </div>
          </Panel>
        )}
      </div>
    </div>
  );
}

export default function ModelsPage() {
  const currency = useCurrency();
  const toast = useToast();
  const canRun = useCan("manager");
  const runs = useApi<ModelRun[]>("ml/runs?limit=10", {
    refreshInterval: (data) => (data?.some((r) => r.run_status === "queued" || r.run_status === "running") ? 3000 : 0),
  });
  const [selected, setSelected] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  const active = runs.data?.some((r) => r.run_status === "queued" || r.run_status === "running");
  const shown = runs.data?.find((r) => r.id === selected) ?? runs.data?.find((r) => r.run_status === "succeeded") ?? runs.data?.[0];

  async function start() {
    setStarting(true);
    try {
      await apiSend("POST", "ml/forecast/run", {});
      toast("Forecast run started. This usually takes under a minute.");
      await runs.mutate();
    } catch (err) {
      toast(err instanceof ApiError ? err.message : "The run could not be started.", "error");
    } finally {
      setStarting(false);
    }
  }

  return (
    <>
      <PageHeader
        title="Model health"
        lede="How accurate the forecasts and warnings have been on your own past data, and whether your sales patterns are shifting. Figures here are measured, not promised."
        actions={
          canRun && (
            <Button variant="primary" onClick={start} busy={starting || active} disabled={active}>
              <Play className="size-4" aria-hidden />
              {active ? "Forecast running" : "Refresh forecasts"}
            </Button>
          )
        }
      />
      {runs.error && <ErrorNote error={runs.error} retry={() => runs.mutate()} />}
      {!runs.data && !runs.error && <Loading />}
      {runs.data && runs.data.length === 0 && (
        <Panel>
          <Empty title="No forecasts yet">Import at least a few months of sales, then refresh forecasts to train the models on your data.</Empty>
        </Panel>
      )}
      {runs.data && runs.data.length > 0 && (
        <div className="grid items-start gap-6 xl:grid-cols-[1fr_300px]">
          <div>{shown && <RunDetail run={shown} currency={currency} />}</div>
          <Panel title="Recent runs" flush>
            <ul>
              {runs.data.map((r) => (
                <li key={r.id}>
                  <button
                    onClick={() => setSelected(r.id)}
                    aria-current={shown?.id === r.id || undefined}
                    className={clsx(
                      "flex w-full items-center justify-between gap-2 border-b border-grout-soft px-4 py-3 text-left",
                      shown?.id === r.id ? "bg-cobalt-pale/50" : "hover:bg-porcelain",
                    )}
                  >
                    <span className="text-[13.5px]">{dateTime(r.completed_at ?? r.started_at)}</span>
                    <Badge tone={STATUS_TONE[r.run_status]}>{r.run_status}</Badge>
                  </button>
                </li>
              ))}
            </ul>
          </Panel>
        </div>
      )}
    </>
  );
}
