"use client";

import Link from "next/link";
import { useMemo } from "react";
import { CategoryBars, SalesTrend } from "@/components/charts";
import { useCurrency } from "@/components/session";
import { coverState, ShelfWall } from "@/components/shelf-wall";
import { Badge, ErrorNote, Panel, Skeleton, Table, Td, Th, toneFor } from "@/components/ui";
import { useApi } from "@/lib/api";
import { branchLabel, days, longDate, money, pct, qty, relative } from "@/lib/format";
import type { Balance, Dashboard, KPI, Page, StockoutRisk } from "@/lib/types";

function headline(balances: Balance[]): { lead: string; follow: string } {
  const out = balances.filter((b) => coverState(b) === "out").length;
  const week = balances.filter((b) => coverState(b) === "critical").length;
  const fortnight = balances.filter((b) => coverState(b) === "watch").length;
  const urgent = out + week;
  if (urgent === 0) return { lead: "Every shelf has at least a week of stock.", follow: `${fortnight} products have under two weeks left.` };
  return {
    lead: `${urgent} ${urgent === 1 ? "shelf is" : "shelves are"} empty or will be within a week.`,
    follow: `${out} already out, ${week} running low, and ${fortnight} more with under two weeks left.`,
  };
}

const KPI_ORDER = ["sales", "stock_value", "coverage", "turnover", "reorder_value", "slow_stock"];

function KpiStrip({ kpis, currency }: { kpis: KPI[]; currency: string }) {
  const ordered = KPI_ORDER.map((k) => kpis.find((x) => x.key === k)).filter((x): x is KPI => Boolean(x));
  return (
    <dl className="grid grid-cols-2 border-y border-grout sm:grid-cols-3 xl:grid-cols-6">
      {ordered.map((k, i) => {
        const value =
          k.unit === "LKR" || k.unit === currency
            ? money(k.value, currency)
            : k.unit === "days"
              ? `${qty(k.value)} days`
              : k.unit === "x/yr"
                ? `${qty(k.value, 1)}×`
                : qty(k.value);
        return (
          <div key={k.key} className={`px-4 py-4 ${i > 0 ? "border-l border-grout-soft" : ""}`}>
            <dt className="text-[13px] text-ink-soft">{k.label}</dt>
            <dd className="cond num mt-1 text-[30px] leading-none font-[720]">{value}</dd>
            <dd className="mt-1.5 text-[12.5px] text-ink-faint">
              {k.change_pct !== null ? (
                <span className={k.change_pct >= 0 ? "text-moss" : "text-brick"}>
                  {k.change_pct >= 0 ? "Up" : "Down"} {Math.abs(k.change_pct).toFixed(0)}% on the previous 30 days
                </span>
              ) : (
                (k.hint ?? "")
              )}
            </dd>
          </div>
        );
      })}
    </dl>
  );
}

export default function OverviewPage() {
  const currency = useCurrency();
  const dash = useApi<Dashboard>("dashboard/summary?days=30");
  const wall = useApi<Page<Balance>>("inventory?limit=500");
  const risks = useApi<StockoutRisk[]>("ml/stockout-risk?level=critical&level=high&level=medium&limit=8");

  const branchNames = useMemo(() => {
    const names: Record<string, string> = {};
    for (const b of dash.data?.branches ?? []) {
      const [code] = b.branch_name.split(" · ");
      names[code] = branchLabel(b.branch_name);
    }
    return names;
  }, [dash.data]);

  const head = wall.data ? headline(wall.data.items) : null;

  return (
    <div className="flex flex-col gap-8">
      <section>
        <p className="mb-2 text-[14px] text-ink-soft">
          {dash.data?.as_of ? `Stock and sales as of ${longDate(dash.data.as_of)}` : "Loading your shop"}
          {dash.data?.last_model_run?.completed_at ? `. Forecasts refreshed ${relative(String(dash.data.last_model_run.completed_at))}.` : ""}
        </p>
        {head ? (
          <>
            <h1 className="cond max-w-[24ch] text-[44px] leading-[1.02] font-[760] tracking-[-0.01em] sm:text-[56px]">{head.lead}</h1>
            <p className="mt-3 max-w-[64ch] text-[16px] text-ink-soft">{head.follow}</p>
          </>
        ) : (
          <Skeleton className="h-28 max-w-2xl" />
        )}
      </section>

      <section aria-label="Shelf wall">
        {wall.error && <ErrorNote error={wall.error} retry={() => wall.mutate()} />}
        {wall.data && wall.data.items.length === 0 && (
          <Panel>
            <p className="text-sm text-ink-soft">
              No stock recorded yet.{" "}
              <Link className="font-medium text-cobalt hover:underline" href="/imports">
                Import products, sales and stock counts
              </Link>{" "}
              to build your shelf wall.
            </p>
          </Panel>
        )}
        {wall.data && wall.data.items.length > 0 && <ShelfWall balances={wall.data.items} branchNames={branchNames} currency={currency} />}
        {!wall.data && !wall.error && <Skeleton className="h-64" />}
      </section>

      {dash.error && <ErrorNote error={dash.error} retry={() => dash.mutate()} />}
      {dash.data && <KpiStrip kpis={dash.data.kpis} currency={currency} />}

      <div className="grid gap-6 xl:grid-cols-[1.6fr_1fr]">
        <Panel title="Daily sales, last 90 days">
          {dash.data ? <SalesTrend data={dash.data.sales_trend} currency={currency} /> : <Skeleton className="h-[240px]" />}
        </Panel>
        <Panel title="Sales by category, last 30 days">
          {dash.data ? (
            <CategoryBars
              data={dash.data.category_mix.map((c) => ({ category: String(c.category), value: Number(c.value) })).slice(0, 8)}
              currency={currency}
            />
          ) : (
            <Skeleton className="h-[240px]" />
          )}
        </Panel>
      </div>

      <div className="grid items-start gap-6 xl:grid-cols-[1fr_1fr]">
        <Panel
          title="Likely to run out in the next 7 days"
          aside={
            <Link href="/insights" className="text-[13.5px] font-medium text-cobalt hover:underline">
              All risks
            </Link>
          }
          flush
        >
          {risks.data && risks.data.length === 0 && <p className="px-5 py-6 text-sm text-ink-soft">No product is at risk of running out this week.</p>}
          {risks.data && risks.data.length > 0 && (
            <Table caption="Products likely to run out">
              <thead>
                <tr>
                  <Th>Product</Th>
                  <Th>Branch</Th>
                  <Th align="right">Chance</Th>
                  <Th align="right">Lasts</Th>
                </tr>
              </thead>
              <tbody>
                {risks.data.map((r) => (
                  <tr key={`${r.product_id}-${r.branch_id}`}>
                    <Td>
                      <Link href={`/forecasts?product=${r.product_id}&branch=${r.branch_id}`} className="font-medium hover:text-cobalt">
                        {r.name}
                      </Link>
                      <span className="block text-[12.5px] text-ink-faint">{r.sku}</span>
                    </Td>
                    <Td>{r.branch_code}</Td>
                    <Td align="right">
                      <Badge tone={toneFor(r.risk_level)}>{pct(r.probability)}</Badge>
                    </Td>
                    <Td align="right">{days(r.days_of_cover)}</Td>
                  </tr>
                ))}
              </tbody>
            </Table>
          )}
          {!risks.data && !risks.error && <Skeleton className="m-5 h-40" />}
          {risks.error && (
            <div className="p-5">
              <ErrorNote error={risks.error} />
            </div>
          )}
        </Panel>

        <Panel title="Branches, last 30 days" flush>
          {dash.data ? (
            <Table caption="Branch performance">
              <thead>
                <tr>
                  <Th>Branch</Th>
                  <Th align="right">Sales</Th>
                  <Th align="right">Stock value</Th>
                  <Th align="right">Turnover</Th>
                  <Th align="right">At risk</Th>
                </tr>
              </thead>
              <tbody>
                {dash.data.branches.map((b) => (
                  <tr key={b.branch_id}>
                    <Td className="font-medium">{branchLabel(b.branch_name)}</Td>
                    <Td align="right">{money(b.sales_value, currency)}</Td>
                    <Td align="right">{money(b.stock_value, currency)}</Td>
                    <Td align="right">{b.turnover === null ? "–" : `${qty(b.turnover, 1)}×`}</Td>
                    <Td align="right">{b.stockout_risks}</Td>
                  </tr>
                ))}
              </tbody>
            </Table>
          ) : (
            <Skeleton className="m-5 h-40" />
          )}
        </Panel>
      </div>
    </div>
  );
}
