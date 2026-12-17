"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { useCan } from "@/components/session";
import { Badge, Button, Empty, ErrorNote, Loading, PageHeader, Panel, Segmented, Table, Td, Th, toneFor, useToast } from "@/components/ui";
import { ApiError, apiSend, qs, useApi } from "@/lib/api";
import { days, longDate, pct, qty } from "@/lib/format";
import { SEGMENT_TONE } from "@/lib/labels";
import type { Anomaly, Segment, StockoutRisk } from "@/lib/types";

type Tab = "risk" | "unusual" | "groups";

export default function InsightsPage() {
  const [tab, setTab] = useState<Tab>("risk");
  return (
    <>
      <PageHeader
        title="Risks and alerts"
        lede="Where stock is likely to run out, sales or stock movements that don't fit the usual pattern, and how each product tends to sell."
        actions={
          <Segmented
            label="Show"
            value={tab}
            onChange={setTab}
            options={[
              { value: "risk", label: "Running out" },
              { value: "unusual", label: "Unusual activity" },
              { value: "groups", label: "Demand groups" },
            ]}
          />
        }
      />
      {tab === "risk" && <RiskTab />}
      {tab === "unusual" && <UnusualTab />}
      {tab === "groups" && <GroupsTab />}
    </>
  );
}

function RiskTab() {
  const [level, setLevel] = useState<"urgent" | "all">("urgent");
  const levels = level === "urgent" ? ["critical", "high", "medium"] : ["critical", "high", "medium", "low"];
  const risks = useApi<StockoutRisk[]>(`ml/stockout-risk${qs({ level: levels, limit: 300 })}`);
  return (
    <Panel
      title="Chance of running out in the next 7 days"
      aside={
        <Segmented
          label="Risk level"
          value={level}
          onChange={setLevel}
          options={[
            { value: "urgent", label: "Medium and above" },
            { value: "all", label: "Everything" },
          ]}
        />
      }
      flush
    >
      {risks.error && (
        <div className="p-5">
          <ErrorNote error={risks.error} retry={() => risks.mutate()} />
        </div>
      )}
      {!risks.data && !risks.error && <Loading />}
      {risks.data && risks.data.length === 0 && <Empty title="Nothing at risk">No product is likely to run out in the next week.</Empty>}
      {risks.data && risks.data.length > 0 && (
        <Table caption="Stockout risk">
          <thead>
            <tr>
              <Th>Product</Th>
              <Th>Branch</Th>
              <Th align="right">Available</Th>
              <Th align="right">Lasts</Th>
              <Th align="right">Chance of running out</Th>
              <Th>
                <span className="sr-only">Links</span>
              </Th>
            </tr>
          </thead>
          <tbody>
            {risks.data.map((r) => (
              <tr key={`${r.product_id}-${r.branch_id}`}>
                <Td>
                  <span className="font-medium">{r.name}</span>
                  <span className="block text-[12.5px] text-ink-faint">{r.sku}</span>
                </Td>
                <Td>{r.branch_code}</Td>
                <Td align="right" className={r.available_stock < 0 ? "text-brick" : ""}>
                  {qty(r.available_stock)}
                </Td>
                <Td align="right">{days(r.days_of_cover)}</Td>
                <Td align="right">
                  <Badge tone={toneFor(r.risk_level)}>
                    {pct(r.probability)} <span className="ml-1 capitalize">{r.risk_level}</span>
                  </Badge>
                </Td>
                <Td align="right">
                  <Link href={`/forecasts?product=${r.product_id}&branch=${r.branch_id}`} className="text-[13.5px] font-medium text-cobalt hover:underline">
                    Forecast
                  </Link>
                </Td>
              </tr>
            ))}
          </tbody>
        </Table>
      )}
      <p className="border-t border-grout-soft px-5 py-3 text-[12.5px] text-ink-faint">
        Negative stock usually means sales were recorded before a delivery was entered. Check the stock movements for those items.
      </p>
    </Panel>
  );
}

const ANOMALY_LABEL: Record<string, string> = {
  demand_spike: "Sales spike",
  demand_collapse: "Sales stopped",
  unexplained_stock_loss: "Unexplained stock loss",
};

function UnusualTab() {
  const canAct = useCan("manager");
  const toast = useToast();
  const [status, setStatus] = useState<"open" | "acknowledged" | "dismissed">("open");
  const list = useApi<Anomaly[]>(`ml/anomalies?status=${status}&limit=200`);
  const [busy, setBusy] = useState<string | null>(null);

  async function decide(a: Anomaly, next: "acknowledged" | "dismissed" | "open") {
    setBusy(a.id);
    try {
      await apiSend("PATCH", `ml/anomalies/${a.id}`, { status: next });
      toast(next === "acknowledged" ? "Marked as reviewed" : next === "dismissed" ? "Dismissed" : "Reopened");
      await list.mutate();
    } catch (err) {
      toast(err instanceof ApiError ? err.message : "That change was not saved.", "error");
    } finally {
      setBusy(null);
    }
  }

  return (
    <Panel
      title="Unusual sales and stock movements"
      aside={
        <Segmented
          label="Status"
          value={status}
          onChange={setStatus}
          options={[
            { value: "open", label: "To review" },
            { value: "acknowledged", label: "Reviewed" },
            { value: "dismissed", label: "Dismissed" },
          ]}
        />
      }
      flush
    >
      {list.error && (
        <div className="p-5">
          <ErrorNote error={list.error} retry={() => list.mutate()} />
        </div>
      )}
      {!list.data && !list.error && <Loading />}
      {list.data && list.data.length === 0 && (
        <Empty title={status === "open" ? "Nothing to review" : "Nothing here"}>
          {status === "open" ? "No unusual sales or stock movements were found in the latest run." : "Items you mark will appear here."}
        </Empty>
      )}
      {list.data && list.data.length > 0 && (
        <ul>
          {list.data.map((a) => (
            <li key={a.id} className="grid gap-3 border-b border-grout-soft px-5 py-4 md:grid-cols-[1fr_auto]">
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <Badge tone={toneFor(a.severity)}>{ANOMALY_LABEL[a.anomaly_type] ?? a.anomaly_type}</Badge>
                  <span className="font-medium">{a.product_name}</span>
                  <span className="text-[13px] text-ink-faint">
                    {a.sku} at {a.branch_code}, {longDate(a.anomaly_date)}
                  </span>
                </div>
                <p className="mt-1.5 max-w-[80ch] text-[14px] text-ink-soft">{a.explanation}</p>
                <p className="num mt-1 text-[12.5px] text-ink-faint">
                  Recorded {qty(a.observed)}, usual level about {qty(a.expected)}
                </p>
              </div>
              {canAct && (
                <div className="flex items-start gap-2">
                  {status === "open" ? (
                    <>
                      <Button size="sm" onClick={() => decide(a, "acknowledged")} busy={busy === a.id}>
                        Mark reviewed
                      </Button>
                      <Button size="sm" variant="quiet" onClick={() => decide(a, "dismissed")} disabled={busy === a.id}>
                        Dismiss
                      </Button>
                    </>
                  ) : (
                    <Button size="sm" variant="quiet" onClick={() => decide(a, "open")} busy={busy === a.id}>
                      Reopen
                    </Button>
                  )}
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}

const GROUP_ADVICE: Record<string, string> = {
  "Fast movers": "Sell often and in volume. Keep safety stock and review weekly.",
  "Consistent sellers": "Steady demand. Standard reorder points work well.",
  "Seasonal products": "Demand rises and falls through the year. Stock up ahead of the peak.",
  "Volatile products": "Demand jumps around. Hold more safety stock or order to confirmed jobs.",
  "Slow movers": "Sell rarely. Order small quantities and avoid tying up cash.",
  "Dormant products": "No recent sales. Consider clearing the stock.",
};

function GroupsTab() {
  const list = useApi<Segment[]>("ml/segments?limit=1000");
  const [group, setGroup] = useState<string | null>(null);
  const groups = useMemo(() => {
    const counts = new Map<string, number>();
    for (const s of list.data ?? []) counts.set(s.segment, (counts.get(s.segment) ?? 0) + 1);
    return [...counts.entries()].sort((a, b) => b[1] - a[1]);
  }, [list.data]);
  const shown = (list.data ?? []).filter((s) => !group || s.segment === group);

  if (list.error) return <ErrorNote error={list.error} retry={() => list.mutate()} />;
  if (!list.data) return <Loading />;
  if (list.data.length === 0) return <Empty title="No demand groups yet">Groups appear after the first forecast run.</Empty>;
  return (
    <div className="grid items-start gap-6 xl:grid-cols-[340px_1fr]">
      <div className="flex flex-col gap-2">
        {groups.map(([name, count]) => (
          <button
            key={name}
            onClick={() => setGroup(group === name ? null : name)}
            aria-pressed={group === name}
            className={`rounded-[var(--radius-control)] border px-4 py-3 text-left transition-colors ${group === name ? "border-ink bg-glaze" : "border-grout bg-glaze/60 hover:border-ink-faint"}`}
          >
            <span className="flex items-center justify-between gap-2">
              <Badge tone={SEGMENT_TONE[name] ?? "neutral"}>{name}</Badge>
              <span className="cond num text-[24px] font-[720]">{count}</span>
            </span>
            <span className="mt-1.5 block text-[13px] text-ink-soft">{GROUP_ADVICE[name] ?? ""}</span>
          </button>
        ))}
      </div>
      <Panel title={group ?? "All products"} flush>
        <Table caption="Products by demand group">
          <thead>
            <tr>
              <Th>Product</Th>
              <Th>Group</Th>
              <Th>Why</Th>
            </tr>
          </thead>
          <tbody>
            {shown.slice(0, 200).map((s) => (
              <tr key={s.product_id}>
                <Td>
                  <span className="font-medium">{s.name}</span>
                  <span className="block text-[12.5px] text-ink-faint">{s.sku}</span>
                </Td>
                <Td>
                  <Badge tone={SEGMENT_TONE[s.segment] ?? "neutral"}>{s.segment}</Badge>
                </Td>
                <Td className="max-w-[56ch] text-[13.5px] text-ink-soft">{s.rationale}</Td>
              </tr>
            ))}
          </tbody>
        </Table>
      </Panel>
    </div>
  );
}
