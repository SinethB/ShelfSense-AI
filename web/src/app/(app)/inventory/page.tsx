"use client";

import { ArrowLeftRight, History, Search, SlidersHorizontal } from "lucide-react";
import { type FormEvent, useState } from "react";
import { useBranches, useDebounced } from "@/components/hooks";
import { useCan, useCurrency } from "@/components/session";
import { coverState, STATES } from "@/components/shelf-wall";
import {
  Badge,
  Button,
  Dialog,
  Empty,
  ErrorNote,
  Field,
  Input,
  Loading,
  PageHeader,
  Pager,
  Panel,
  Select,
  Table,
  Td,
  Th,
  type Tone,
  useToast,
} from "@/components/ui";
import { ApiError, apiSend, qs, useApi } from "@/lib/api";
import { dateTime, days, money, qty } from "@/lib/format";
import type { Balance, InventoryEvent, Page } from "@/lib/types";

const STATE_TONE: Record<string, Tone> = { out: "critical", critical: "critical", watch: "watch", healthy: "healthy", excess: "info", idle: "neutral" };
const EVENT_LABEL: Record<string, string> = {
  sale: "Sale",
  return: "Customer return",
  purchase_receipt: "Delivery received",
  adjustment: "Adjustment",
  correction: "Correction",
  transfer_in: "Transfer in",
  transfer_out: "Transfer out",
  opening_balance: "Opening count",
};

export default function InventoryPage() {
  const currency = useCurrency();
  const canEdit = useCan("manager");
  const branches = useBranches();
  const [search, setSearch] = useState("");
  const [branch, setBranch] = useState("");
  const [lowOnly, setLowOnly] = useState(false);
  const [offset, setOffset] = useState(0);
  const q = useDebounced(search);
  const limit = 50;
  const list = useApi<Page<Balance>>(`inventory${qs({ q, branch_id: branch, low_cover: lowOnly, limit, offset })}`, { keepPreviousData: true });

  const [adjusting, setAdjusting] = useState<Balance | null>(null);
  const [moving, setMoving] = useState<Balance | null>(null);
  const [history, setHistory] = useState<Balance | null>(null);

  return (
    <>
      <PageHeader
        title="Stock"
        lede="Quantities come from the stock ledger: every sale, delivery, transfer and adjustment is recorded and never edited, so each number can be traced."
      />
      <div className="mb-4 flex flex-wrap items-end gap-3">
        <div className="relative w-full max-w-xs">
          <Search className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-ink-faint" aria-hidden />
          <Input
            aria-label="Search by name or SKU"
            placeholder="Search by name or SKU"
            className="pl-9"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              setOffset(0);
            }}
          />
        </div>
        <Select
          aria-label="Branch"
          className="w-auto"
          value={branch}
          onChange={(e) => {
            setBranch(e.target.value);
            setOffset(0);
          }}
        >
          <option value="">All branches</option>
          {branches.data?.map((b) => (
            <option key={b.id} value={b.id}>
              {b.name}
            </option>
          ))}
        </Select>
        <label className="flex h-10 items-center gap-2 text-sm text-ink-soft">
          <input
            type="checkbox"
            className="size-4 accent-cobalt"
            checked={lowOnly}
            onChange={(e) => {
              setLowOnly(e.target.checked);
              setOffset(0);
            }}
          />
          Under two weeks of cover only
        </label>
      </div>

      <Panel flush>
        {list.error && (
          <div className="p-5">
            <ErrorNote error={list.error} retry={() => list.mutate()} />
          </div>
        )}
        {!list.data && !list.error && <Loading label="Loading stock" />}
        {list.data && list.data.items.length === 0 && <Empty title="Nothing matches">Try a different search or branch, or clear the low-cover filter.</Empty>}
        {list.data && list.data.items.length > 0 && (
          <>
            <Table caption="Stock by product and branch">
              <thead>
                <tr>
                  <Th>Product</Th>
                  <Th>Branch</Th>
                  <Th align="right">In stock</Th>
                  <Th align="right">Sells per day</Th>
                  <Th>Lasts</Th>
                  <Th align="right">Value at cost</Th>
                  <Th>
                    <span className="sr-only">Actions</span>
                  </Th>
                </tr>
              </thead>
              <tbody>
                {list.data.items.map((b) => {
                  const state = coverState(b);
                  return (
                    <tr key={`${b.product_id}-${b.branch_id}`} className="hover:bg-porcelain/60">
                      <Td>
                        <span className="font-medium">{b.name}</span>
                        <span className="block text-[12.5px] text-ink-faint">
                          {b.sku}
                          {b.category ? `, ${b.category}` : ""}
                        </span>
                      </Td>
                      <Td>{b.branch_code}</Td>
                      <Td align="right" className={b.quantity < 0 ? "text-brick" : ""}>
                        {qty(b.quantity)}
                      </Td>
                      <Td align="right">{qty(b.avg_daily_demand, 1)}</Td>
                      <Td>
                        <Badge tone={STATE_TONE[state]}>
                          {state === "healthy" || state === "excess" ? days(b.days_of_cover) : STATES.find((s) => s.key === state)?.label}
                        </Badge>
                      </Td>
                      <Td align="right">{money(b.stock_value, currency)}</Td>
                      <Td align="right">
                        <div className="flex justify-end gap-1">
                          <Button size="sm" variant="quiet" onClick={() => setHistory(b)} aria-label={`Movement history for ${b.sku} at ${b.branch_code}`}>
                            <History className="size-4" aria-hidden />
                          </Button>
                          {canEdit && (
                            <>
                              <Button size="sm" variant="quiet" onClick={() => setAdjusting(b)} aria-label={`Adjust ${b.sku} at ${b.branch_code}`}>
                                <SlidersHorizontal className="size-4" aria-hidden />
                              </Button>
                              <Button size="sm" variant="quiet" onClick={() => setMoving(b)} aria-label={`Transfer ${b.sku} from ${b.branch_code}`}>
                                <ArrowLeftRight className="size-4" aria-hidden />
                              </Button>
                            </>
                          )}
                        </div>
                      </Td>
                    </tr>
                  );
                })}
              </tbody>
            </Table>
            <Pager total={list.data.total} limit={limit} offset={offset} onChange={setOffset} />
          </>
        )}
      </Panel>

      <AdjustDialog balance={adjusting} onClose={() => setAdjusting(null)} onDone={() => list.mutate()} />
      <TransferDialog balance={moving} onClose={() => setMoving(null)} onDone={() => list.mutate()} />
      <HistoryDialog balance={history} onClose={() => setHistory(null)} />
    </>
  );
}

function AdjustDialog({ balance, onClose, onDone }: { balance: Balance | null; onClose: () => void; onDone: () => void }) {
  const toast = useToast();
  const [delta, setDelta] = useState("");
  const [reason, setReason] = useState("");
  const [kind, setKind] = useState<"adjustment" | "correction">("adjustment");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  function close() {
    setDelta("");
    setReason("");
    setError(null);
    onClose();
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!balance) return;
    const n = Number(delta);
    if (!Number.isFinite(n) || n === 0) return setError("Enter a quantity other than zero. Use a minus sign to remove stock.");
    if (reason.trim().length < 3) return setError("Say why the stock is changing. This is kept in the audit log.");
    setBusy(true);
    try {
      await apiSend("POST", "inventory/adjustments", {
        branch_id: balance.branch_id,
        product_id: balance.product_id,
        quantity_delta: delta,
        reason,
        event_type: kind,
      });
      toast(`Stock adjusted for ${balance.sku} at ${balance.branch_code}`);
      onDone();
      close();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "The adjustment was not saved.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog open={balance !== null} onClose={close} title="Adjust stock">
      {balance && (
        <form onSubmit={submit} className="flex flex-col gap-4">
          <p className="text-sm text-ink-soft">
            {balance.name} at {balance.branch_code} has <strong className="text-ink">{qty(balance.quantity)}</strong> in stock. Adjustments add a new ledger
            entry; nothing is overwritten.
          </p>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Change in quantity" hint="For example -3 for breakage">
              {(id) => <Input id={id} inputMode="decimal" value={delta} onChange={(e) => setDelta(e.target.value)} required />}
            </Field>
            <Field label="Type">
              {(id) => (
                <Select id={id} value={kind} onChange={(e) => setKind(e.target.value as typeof kind)}>
                  <option value="adjustment">Adjustment</option>
                  <option value="correction">Count correction</option>
                </Select>
              )}
            </Field>
          </div>
          <Field label="Reason">
            {(id) => <Input id={id} value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} placeholder="Broken in storage, recount, ..." />}
          </Field>
          {error && (
            <p role="alert" className="text-sm text-brick">
              {error}
            </p>
          )}
          <div className="flex justify-end gap-2">
            <Button type="button" variant="quiet" onClick={close}>
              Cancel
            </Button>
            <Button type="submit" variant="primary" busy={busy}>
              Save adjustment
            </Button>
          </div>
        </form>
      )}
    </Dialog>
  );
}

function TransferDialog({ balance, onClose, onDone }: { balance: Balance | null; onClose: () => void; onDone: () => void }) {
  const toast = useToast();
  const branches = useBranches();
  const [to, setTo] = useState("");
  const [amount, setAmount] = useState("");
  const [note, setNote] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  function close() {
    setTo("");
    setAmount("");
    setNote("");
    setError(null);
    onClose();
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!balance) return;
    if (!to) return setError("Choose the branch receiving the stock.");
    if (!(Number(amount) > 0)) return setError("Enter how many units to move.");
    setBusy(true);
    try {
      await apiSend("POST", "inventory/transfers", {
        from_branch_id: balance.branch_id,
        to_branch_id: to,
        product_id: balance.product_id,
        quantity: amount,
        note: note || null,
      });
      toast(`Transfer recorded for ${balance.sku}`);
      onDone();
      close();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "The transfer was not saved.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog open={balance !== null} onClose={close} title="Transfer stock">
      {balance && (
        <form onSubmit={submit} className="flex flex-col gap-4">
          <p className="text-sm text-ink-soft">
            Move {balance.name} out of {balance.branch_code}, which has <strong className="text-ink">{qty(balance.quantity)}</strong> available.
          </p>
          <div className="grid grid-cols-2 gap-3">
            <Field label="To branch">
              {(id) => (
                <Select id={id} value={to} onChange={(e) => setTo(e.target.value)}>
                  <option value="">Choose a branch</option>
                  {branches.data
                    ?.filter((b) => b.id !== balance.branch_id && b.is_active)
                    .map((b) => (
                      <option key={b.id} value={b.id}>
                        {b.name}
                      </option>
                    ))}
                </Select>
              )}
            </Field>
            <Field label="Quantity">{(id) => <Input id={id} inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} />}</Field>
          </div>
          <Field label="Note (optional)">{(id) => <Input id={id} value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} />}</Field>
          {error && (
            <p role="alert" className="text-sm text-brick">
              {error}
            </p>
          )}
          <div className="flex justify-end gap-2">
            <Button type="button" variant="quiet" onClick={close}>
              Cancel
            </Button>
            <Button type="submit" variant="primary" busy={busy}>
              Record transfer
            </Button>
          </div>
        </form>
      )}
    </Dialog>
  );
}

function HistoryDialog({ balance, onClose }: { balance: Balance | null; onClose: () => void }) {
  const events = useApi<InventoryEvent[]>(
    balance ? `inventory/movements${qs({ product_id: balance.product_id, branch_id: balance.branch_id, limit: 60 })}` : null,
  );
  return (
    <Dialog open={balance !== null} onClose={onClose} title={balance ? `${balance.sku} at ${balance.branch_code}` : "History"} wide>
      {events.error && <ErrorNote error={events.error} />}
      {!events.data && !events.error && <Loading label="Loading movements" />}
      {events.data && events.data.length === 0 && <p className="text-sm text-ink-soft">No movements recorded yet.</p>}
      {events.data && events.data.length > 0 && (
        <div className="max-h-[60vh] overflow-y-auto">
          <Table caption="Stock movements, newest first">
            <thead>
              <tr>
                <Th>When</Th>
                <Th>Movement</Th>
                <Th align="right">Change</Th>
                <Th>Note</Th>
              </tr>
            </thead>
            <tbody>
              {events.data.map((e) => {
                const d = Number(e.quantity_delta);
                return (
                  <tr key={e.id}>
                    <Td className="whitespace-nowrap text-ink-soft">{dateTime(e.occurred_at)}</Td>
                    <Td>{EVENT_LABEL[e.event_type] ?? e.event_type}</Td>
                    <Td align="right" className={d < 0 ? "text-brick" : "text-moss"}>
                      {d > 0 ? "+" : ""}
                      {qty(d)}
                    </Td>
                    <Td className="max-w-[260px] truncate text-ink-soft">{e.note ?? ""}</Td>
                  </tr>
                );
              })}
            </tbody>
          </Table>
        </div>
      )}
    </Dialog>
  );
}
