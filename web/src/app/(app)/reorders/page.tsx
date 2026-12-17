"use client";

import clsx from "clsx";
import { ChevronDown } from "lucide-react";
import { useState } from "react";
import { useCan, useCurrency } from "@/components/session";
import { Badge, Button, Empty, ErrorNote, Loading, PageHeader, Pager, Panel, Segmented, useToast } from "@/components/ui";
import { ApiError, apiSend, qs, useApi } from "@/lib/api";
import { money, qty, shortDate } from "@/lib/format";
import type { Page, Recommendation } from "@/lib/types";

type Status = "pending" | "approved" | "dismissed";
type Kind = "all" | "reorder" | "transfer";

function dueLabel(date: string | null): { text: string; overdue: boolean } {
  if (!date) return { text: "No date", overdue: false };
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  const due = new Date(`${date}T00:00:00`);
  const diff = Math.round((due.getTime() - today.getTime()) / 86_400_000);
  if (diff < 0) return { text: `Overdue since ${shortDate(date)}`, overdue: true };
  if (diff === 0) return { text: "Order today", overdue: true };
  return { text: `Order by ${shortDate(date)}`, overdue: false };
}

function Row({ rec, currency, canDecide, onDecided }: { rec: Recommendation; currency: string; canDecide: boolean; onDecided: () => void }) {
  const toast = useToast();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState<"approve" | "dismiss" | null>(null);
  const due = dueLabel(rec.order_by_date);
  const isTransfer = rec.rec_type === "transfer";

  async function decide(decision: "approve" | "dismiss") {
    setBusy(decision);
    try {
      await apiSend("POST", `recommendations/${rec.id}/${decision}`, {});
      toast(
        decision === "approve"
          ? `Approved ${rec.sku} for ${rec.branch_code}. Raise the order with your supplier.`
          : `Dismissed ${rec.sku} for ${rec.branch_code}`,
      );
      onDecided();
    } catch (err) {
      toast(err instanceof ApiError ? err.message : "That decision was not saved.", "error");
    } finally {
      setBusy(null);
    }
  }

  return (
    <li className="border-b border-grout-soft">
      <div className="grid items-center gap-x-6 gap-y-2 px-5 py-4 md:grid-cols-[minmax(0,1.6fr)_120px_140px_minmax(0,1fr)_auto]">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={isTransfer ? "info" : "neutral"}>{isTransfer ? `Transfer from ${rec.source_branch_code}` : "Purchase"}</Badge>
            <span className="truncate font-medium">{rec.name}</span>
          </div>
          <p className="mt-0.5 text-[12.5px] text-ink-faint">
            {rec.sku} for {rec.branch_code}
          </p>
        </div>
        <div>
          <p className="cond num text-[26px] leading-none font-[720]">{qty(rec.suggested_quantity)}</p>
          <p className="text-[12px] text-ink-faint">units</p>
        </div>
        <div>
          <p className="num font-semibold">{isTransfer ? "No purchase" : money(rec.estimated_cost, currency)}</p>
          <p className="text-[12px] text-ink-faint">{isTransfer ? "moves existing stock" : "estimated cost"}</p>
        </div>
        <p className={clsx("text-[13.5px]", due.overdue && rec.status === "pending" ? "font-medium text-brick" : "text-ink-soft")}>
          {rec.status === "pending" ? due.text : ""}
        </p>
        <div className="flex items-center justify-end gap-2">
          {canDecide && rec.status === "pending" && (
            <>
              <Button size="sm" variant="primary" busy={busy === "approve"} disabled={busy !== null} onClick={() => decide("approve")}>
                Approve
              </Button>
              <Button size="sm" variant="quiet" busy={busy === "dismiss"} disabled={busy !== null} onClick={() => decide("dismiss")}>
                Dismiss
              </Button>
            </>
          )}
          {rec.status !== "pending" && (
            <Badge tone={rec.status === "approved" ? "healthy" : "neutral"}>{rec.status === "approved" ? "Approved" : "Dismissed"}</Badge>
          )}
          <Button size="sm" variant="quiet" aria-expanded={open} aria-label={open ? "Hide the working" : "Show the working"} onClick={() => setOpen(!open)}>
            <ChevronDown className={clsx("size-4 transition-transform", open && "rotate-180")} aria-hidden />
          </Button>
        </div>
      </div>
      {open && (
        <div className="grid gap-4 bg-porcelain/70 px-5 py-4 md:grid-cols-[1.4fr_1fr]">
          <p className="max-w-[72ch] text-[14px] text-ink-soft">{rec.explanation}</p>
          {!isTransfer && (
            <dl className="num grid grid-cols-2 gap-x-6 gap-y-1.5 text-[13px]">
              <dt className="text-ink-faint">Stock plus on order</dt>
              <dd className="text-right">{qty(rec.inventory_position)}</dd>
              <dt className="text-ink-faint">Safety stock</dt>
              <dd className="text-right">{qty(rec.safety_stock, 1)}</dd>
              <dt className="text-ink-faint">Reorder point</dt>
              <dd className="text-right">{qty(rec.reorder_point, 1)}</dd>
              <dt className="text-ink-faint">Lead time</dt>
              <dd className="text-right">{rec.inputs.lead_time ? `${qty(Number(rec.inputs.lead_time))} days` : "–"}</dd>
              <dt className="text-ink-faint">Target service level</dt>
              <dd className="text-right">{rec.inputs.service_level ? `${Math.round(Number(rec.inputs.service_level) * 100)}%` : "–"}</dd>
            </dl>
          )}
        </div>
      )}
    </li>
  );
}

export default function ReordersPage() {
  const currency = useCurrency();
  const canDecide = useCan("manager");
  const [status, setStatus] = useState<Status>("pending");
  const [kind, setKind] = useState<Kind>("all");
  const [offset, setOffset] = useState(0);
  const limit = 30;
  const list = useApi<Page<Recommendation>>(`recommendations${qs({ status, rec_type: kind === "all" ? null : kind, limit, offset })}`, {
    keepPreviousData: true,
  });

  return (
    <>
      <PageHeader
        title="Reorders"
        lede="Suggested purchases and transfers between branches, most urgent first. Nothing is ordered automatically: approving records your decision so you can raise the order with the supplier."
      />
      <div className="mb-4 flex flex-wrap gap-3">
        <Segmented
          label="Status"
          value={status}
          onChange={(v) => {
            setStatus(v);
            setOffset(0);
          }}
          options={[
            { value: "pending", label: "Waiting for a decision" },
            { value: "approved", label: "Approved" },
            { value: "dismissed", label: "Dismissed" },
          ]}
        />
        <Segmented
          label="Type"
          value={kind}
          onChange={(v) => {
            setKind(v);
            setOffset(0);
          }}
          options={[
            { value: "all", label: "All" },
            { value: "reorder", label: "Purchases" },
            { value: "transfer", label: "Transfers" },
          ]}
        />
      </div>
      <Panel flush>
        {list.error && (
          <div className="p-5">
            <ErrorNote error={list.error} retry={() => list.mutate()} />
          </div>
        )}
        {!list.data && !list.error && <Loading label="Loading suggestions" />}
        {list.data && list.data.items.length === 0 && (
          <Empty title={status === "pending" ? "Nothing to decide" : "Nothing here yet"}>
            {status === "pending"
              ? "Every shelf has enough stock or stock on order. New suggestions appear after each forecast run."
              : "Suggestions you decide on are listed here."}
          </Empty>
        )}
        {list.data && list.data.items.length > 0 && (
          <>
            <ul>
              {list.data.items.map((r) => (
                <Row key={r.id} rec={r} currency={currency} canDecide={canDecide} onDecided={() => list.mutate()} />
              ))}
            </ul>
            <Pager total={list.data.total} limit={limit} offset={offset} onChange={setOffset} />
          </>
        )}
      </Panel>
    </>
  );
}
