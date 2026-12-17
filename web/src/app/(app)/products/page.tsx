"use client";

import { Plus, Search } from "lucide-react";
import { type FormEvent, useState } from "react";
import { useDebounced } from "@/components/hooks";
import { useCan, useCurrency } from "@/components/session";
import { Badge, Button, Dialog, Empty, ErrorNote, Field, Input, Loading, PageHeader, Pager, Panel, Select, Table, Td, Th, useToast } from "@/components/ui";
import { ApiError, apiSend, qs, useApi } from "@/lib/api";
import { money, qty } from "@/lib/format";
import { SEGMENT_TONE } from "@/lib/labels";
import type { Page, Product } from "@/lib/types";

export default function ProductsPage() {
  const currency = useCurrency();
  const canEdit = useCan("manager");
  const [search, setSearch] = useState("");
  const [category, setCategory] = useState("");
  const [offset, setOffset] = useState(0);
  const [adding, setAdding] = useState(false);
  const q = useDebounced(search);
  const limit = 50;
  const categories = useApi<string[]>("products/categories");
  const list = useApi<Page<Product>>(`products${qs({ q, category, limit, offset })}`, { keepPreviousData: true });

  return (
    <>
      <PageHeader
        title="Products"
        lede="Your catalogue, with the demand group each product falls into. Groups come from how the product actually sells: how often, how steadily and how recently."
        actions={
          canEdit && (
            <Button variant="primary" onClick={() => setAdding(true)}>
              <Plus className="size-4" aria-hidden />
              Add product
            </Button>
          )
        }
      />
      <div className="mb-4 flex flex-wrap gap-3">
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
          aria-label="Category"
          className="w-auto"
          value={category}
          onChange={(e) => {
            setCategory(e.target.value);
            setOffset(0);
          }}
        >
          <option value="">All categories</option>
          {categories.data?.map((c) => (
            <option key={c}>{c}</option>
          ))}
        </Select>
      </div>
      <Panel flush>
        {list.error && (
          <div className="p-5">
            <ErrorNote error={list.error} retry={() => list.mutate()} />
          </div>
        )}
        {!list.data && !list.error && <Loading label="Loading products" />}
        {list.data && list.data.items.length === 0 && (
          <Empty title={search || category ? "Nothing matches" : "No products yet"}>
            {search || category ? "Try another search or category." : "Import your product list from the Data imports page, or add products one at a time."}
          </Empty>
        )}
        {list.data && list.data.items.length > 0 && (
          <>
            <Table caption="Products">
              <thead>
                <tr>
                  <Th>Product</Th>
                  <Th>Category</Th>
                  <Th>Demand group</Th>
                  <Th align="right">In stock</Th>
                  <Th align="right">Price</Th>
                  <Th align="right">Cost</Th>
                  <Th align="right">Lead time</Th>
                  <Th align="right">Order in packs of</Th>
                </tr>
              </thead>
              <tbody>
                {list.data.items.map((p) => (
                  <tr key={p.id} className="hover:bg-porcelain/60">
                    <Td>
                      <span className="font-medium">{p.name}</span>
                      <span className="block text-[12.5px] text-ink-faint">
                        {p.sku}
                        {p.brand ? `, ${p.brand}` : ""}
                      </span>
                    </Td>
                    <Td>{p.category ?? "–"}</Td>
                    <Td>
                      {p.segment ? (
                        <Badge tone={SEGMENT_TONE[p.segment] ?? "neutral"}>{p.segment}</Badge>
                      ) : (
                        <span className="text-ink-faint">Not yet grouped</span>
                      )}
                    </Td>
                    <Td align="right">
                      {qty(p.stock_on_hand)} <span className="text-ink-faint">{p.unit}</span>
                    </Td>
                    <Td align="right">{money(p.selling_price, currency, false)}</Td>
                    <Td align="right">{money(p.unit_cost, currency, false)}</Td>
                    <Td align="right">{p.lead_time_days === null ? "–" : `${p.lead_time_days} days`}</Td>
                    <Td align="right">{p.pack_size ? qty(p.pack_size) : "–"}</Td>
                  </tr>
                ))}
              </tbody>
            </Table>
            <Pager total={list.data.total} limit={limit} offset={offset} onChange={setOffset} />
          </>
        )}
      </Panel>
      <AddProduct open={adding} onClose={() => setAdding(false)} onDone={() => list.mutate()} categories={categories.data ?? []} />
    </>
  );
}

function AddProduct({ open, onClose, onDone, categories }: { open: boolean; onClose: () => void; onDone: () => void; categories: string[] }) {
  const toast = useToast();
  const empty = { sku: "", name: "", category: "", unit: "pcs", selling_price: "", unit_cost: "", lead_time_days: "", minimum_order_qty: "", pack_size: "" };
  const [form, setForm] = useState(empty);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const set = (k: keyof typeof empty) => (e: { target: { value: string } }) => setForm((f) => ({ ...f, [k]: e.target.value }));

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    if (!/^[A-Za-z0-9._/-]+$/.test(form.sku)) return setError("SKU can use letters, numbers, dots, dashes, slashes and underscores.");
    if (!form.name.trim()) return setError("Enter the product name.");
    const body: Record<string, unknown> = { sku: form.sku, name: form.name, unit: form.unit || "pcs" };
    if (form.category) body.category = form.category;
    for (const k of ["selling_price", "unit_cost", "minimum_order_qty", "pack_size"] as const) if (form[k]) body[k] = form[k];
    if (form.lead_time_days) body.lead_time_days = Number(form.lead_time_days);
    setBusy(true);
    try {
      await apiSend("POST", "products", body);
      toast(`Added ${form.sku}`);
      setForm(empty);
      onDone();
      onClose();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "The product was not saved.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog open={open} onClose={onClose} title="Add product">
      <form onSubmit={submit} className="grid grid-cols-2 gap-3">
        <Field label="SKU">{(id) => <Input id={id} value={form.sku} onChange={set("sku")} maxLength={100} required />}</Field>
        <Field label="Unit">{(id) => <Input id={id} value={form.unit} onChange={set("unit")} placeholder="pcs, box, sqm, bag" />}</Field>
        <div className="col-span-2">
          <Field label="Name">{(id) => <Input id={id} value={form.name} onChange={set("name")} maxLength={200} required />}</Field>
        </div>
        <div className="col-span-2">
          <Field label="Category">
            {(id) => (
              <>
                <Input id={id} list="category-options" value={form.category} onChange={set("category")} maxLength={120} />
                <datalist id="category-options">
                  {categories.map((c) => (
                    <option key={c} value={c} />
                  ))}
                </datalist>
              </>
            )}
          </Field>
        </div>
        <Field label="Selling price">{(id) => <Input id={id} inputMode="decimal" value={form.selling_price} onChange={set("selling_price")} />}</Field>
        <Field label="Unit cost">{(id) => <Input id={id} inputMode="decimal" value={form.unit_cost} onChange={set("unit_cost")} />}</Field>
        <Field label="Supplier lead time (days)">
          {(id) => <Input id={id} inputMode="numeric" value={form.lead_time_days} onChange={set("lead_time_days")} />}
        </Field>
        <Field label="Minimum order">{(id) => <Input id={id} inputMode="decimal" value={form.minimum_order_qty} onChange={set("minimum_order_qty")} />}</Field>
        <Field label="Pack size">{(id) => <Input id={id} inputMode="decimal" value={form.pack_size} onChange={set("pack_size")} />}</Field>
        {error && (
          <p role="alert" className="col-span-2 text-sm text-brick">
            {error}
          </p>
        )}
        <div className="col-span-2 mt-1 flex justify-end gap-2">
          <Button type="button" variant="quiet" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" variant="primary" busy={busy}>
            Add product
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
