"use client";

import clsx from "clsx";
import { Search } from "lucide-react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { ForecastChart } from "@/components/charts";
import { useDebounced } from "@/components/hooks";
import { Empty, ErrorNote, Input, Loading, PageHeader, Pager, Panel } from "@/components/ui";
import { qs, useApi } from "@/lib/api";
import { qty } from "@/lib/format";
import type { ForecastRow, ForecastSeries, Page } from "@/lib/types";

const HORIZONS: Array<{ key: string; label: string }> = [
  { key: "7_day", label: "Next 7 days" },
  { key: "14_day", label: "Next 14 days" },
  { key: "30_day", label: "Next 30 days" },
];

type Driver = { phrase: string; feature: string; direction: "up" | "down"; contribution: number };

function Detail({ product, branch }: { product: string; branch: string }) {
  const series = useApi<ForecastSeries>(`ml/forecast/${product}/${branch}`);
  if (series.error) return <ErrorNote error={series.error} retry={() => series.mutate()} />;
  if (!series.data) return <Loading label="Loading forecast" />;
  const s = series.data;
  const drivers = (s.explanation?.drivers as Driver[] | undefined) ?? [];
  return (
    <div className="flex flex-col gap-6">
      <div>
        <h2 className="cond text-[34px] leading-none font-[740]">{s.name}</h2>
        <p className="mt-1.5 text-[14px] text-ink-soft">
          {s.sku} at {s.branch_code}
        </p>
      </div>
      <dl className="grid grid-cols-3 border-y border-grout">
        {HORIZONS.map((h, i) => {
          const t = s.totals[h.key];
          return (
            <div key={h.key} className={clsx("px-4 py-3.5", i > 0 && "border-l border-grout-soft")}>
              <dt className="text-[13px] text-ink-soft">{h.label}</dt>
              <dd className="cond num mt-1 text-[30px] leading-none font-[720]">{t ? qty(t.p50) : "–"}</dd>
              {t && (
                <dd className="num mt-1.5 text-[12.5px] text-ink-faint">
                  Likely between {qty(t.p10)} and {qty(t.p90)}
                </dd>
              )}
            </div>
          );
        })}
      </dl>
      <div>
        <ForecastChart history={s.history} forecast={s.forecast} unit="units" />
        <p className="mt-2 flex flex-wrap gap-x-5 gap-y-1 text-[12.5px] text-ink-faint">
          <span className="flex items-center gap-1.5">
            <span className="h-0.5 w-4 bg-ink" aria-hidden />
            Units sold
          </span>
          <span className="flex items-center gap-1.5">
            <span className="h-0.5 w-4 bg-cobalt" aria-hidden />
            Most likely demand
          </span>
          <span className="flex items-center gap-1.5">
            <span className="h-2.5 w-4 bg-cobalt/15" aria-hidden />
            Likely range (10th to 90th percentile)
          </span>
        </p>
      </div>
      {s.explanation && (
        <div className="rounded-[var(--radius-control)] bg-porcelain px-4 py-3.5">
          <p className="text-[14.5px]">{String(s.explanation.summary ?? "")}</p>
          {drivers.length > 0 && (
            <ul className="mt-2.5 flex flex-col gap-1 text-[13.5px] text-ink-soft">
              {drivers.map((d) => (
                <li key={d.feature} className="flex items-center gap-2">
                  <span className={clsx("w-14 shrink-0 text-[12.5px] font-medium", d.direction === "up" ? "text-moss" : "text-brick")}>
                    {d.direction === "up" ? "Raises" : "Lowers"}
                  </span>
                  {d.phrase}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
      <p className="text-[12.5px] text-ink-faint">Model {s.model_version}. How accurate past forecasts were is shown on the Model health page.</p>
    </div>
  );
}

function Forecasts() {
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const [search, setSearch] = useState("");
  const [offset, setOffset] = useState(0);
  const q = useDebounced(search);
  const limit = 40;
  const list = useApi<Page<ForecastRow>>(`ml/forecast${qs({ q, limit, offset })}`, { keepPreviousData: true });

  const first = list.data?.items[0];
  const product = params.get("product") ?? first?.product_id ?? null;
  const branch = params.get("branch") ?? first?.branch_id ?? null;

  function select(row: ForecastRow) {
    router.replace(`${pathname}?product=${row.product_id}&branch=${row.branch_id}`, { scroll: false });
  }

  return (
    <div className="grid items-start gap-6 xl:grid-cols-[400px_1fr]">
      <Panel flush className="xl:sticky xl:top-6">
        <div className="border-b border-grout-soft p-3">
          <div className="relative">
            <Search className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-ink-faint" aria-hidden />
            <Input
              aria-label="Search forecasts"
              placeholder="Search by name or SKU"
              className="pl-9"
              value={search}
              onChange={(e) => {
                setSearch(e.target.value);
                setOffset(0);
              }}
            />
          </div>
        </div>
        {list.error && (
          <div className="p-4">
            <ErrorNote error={list.error} retry={() => list.mutate()} />
          </div>
        )}
        {!list.data && !list.error && <Loading />}
        {list.data && list.data.items.length === 0 && (
          <Empty title={q ? "Nothing matches" : "No forecasts yet"}>
            {q ? "Try another search." : "Import sales history, then run the forecast from the Model health page."}
          </Empty>
        )}
        {list.data && list.data.items.length > 0 && (
          <>
            <ul className="max-h-[62vh] overflow-y-auto">
              {list.data.items.map((r) => {
                const active = r.product_id === product && r.branch_id === branch;
                return (
                  <li key={`${r.product_id}-${r.branch_id}`}>
                    <button
                      onClick={() => select(r)}
                      aria-current={active || undefined}
                      className={clsx(
                        "flex w-full items-center justify-between gap-3 border-b border-grout-soft px-4 py-2.5 text-left",
                        active ? "bg-cobalt-pale/60" : "hover:bg-porcelain",
                      )}
                    >
                      <span className="min-w-0">
                        <span className="block truncate text-[14px] font-medium">{r.name}</span>
                        <span className="block text-[12.5px] text-ink-faint">
                          {r.sku} at {r.branch_code}
                        </span>
                      </span>
                      <span className="num shrink-0 text-right">
                        <span className="block text-[14px] font-semibold">{qty(r.d30)}</span>
                        <span className="block text-[11.5px] text-ink-faint">next 30 days</span>
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
            <Pager total={list.data.total} limit={limit} offset={offset} onChange={setOffset} />
          </>
        )}
      </Panel>
      <Panel>
        {product && branch ? <Detail product={product} branch={branch} /> : <p className="text-sm text-ink-soft">Choose a product to see its forecast.</p>}
      </Panel>
    </div>
  );
}

export default function ForecastsPage() {
  return (
    <>
      <PageHeader
        title="Demand forecast"
        lede="Expected sales for each product at each branch, with a likely range rather than a single guess. Busy weeks, Poya days and holidays are taken into account."
      />
      <Suspense fallback={<Loading />}>
        <Forecasts />
      </Suspense>
    </>
  );
}
