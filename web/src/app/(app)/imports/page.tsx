"use client";

import clsx from "clsx";
import { FileSpreadsheet, Upload } from "lucide-react";
import { type ChangeEvent, type DragEvent, useRef, useState } from "react";
import { useCan } from "@/components/session";
import { Badge, Button, Dialog, Empty, ErrorNote, Field, Loading, PageHeader, Panel, Select, Table, Td, Th, toneFor, useToast } from "@/components/ui";
import { ApiError, apiSend, useApi } from "@/lib/api";
import { dateTime, qty } from "@/lib/format";
import type { ImportJob, ImportJobDetail, ImportKind, ImportPreview, ImportTemplateField, QualityIssue } from "@/lib/types";

const KINDS: Array<{ value: ImportKind; label: string; help: string }> = [
  { value: "products", label: "Products", help: "SKU, name, category, unit, price, cost, lead time" },
  { value: "suppliers", label: "Suppliers", help: "Supplier code, name, lead time" },
  { value: "sales", label: "Sales", help: "Invoice number, date, branch, SKU, quantity, price. Returns can be negative quantities." },
  { value: "inventory_snapshots", label: "Stock counts", help: "Date, branch, SKU, quantity counted" },
  { value: "purchases", label: "Purchases and deliveries", help: "PO number, supplier, branch, SKU, quantity, dates" },
];
const MAX_MB = 15;

function Step({ n, title, children, done }: { n: number; title: string; children: React.ReactNode; done?: boolean }) {
  return (
    <section className="grid gap-4 md:grid-cols-[44px_1fr]">
      <span
        className={clsx(
          "cond flex size-10 items-center justify-center rounded-full text-[20px] font-[740]",
          done ? "bg-moss text-white" : "border border-grout bg-glaze text-ink",
        )}
        aria-hidden
      >
        {n}
      </span>
      <div className="min-w-0">
        <h2 className="semi-cond mb-3 text-[19px] font-[650]">{title}</h2>
        {children}
      </div>
    </section>
  );
}

function IssueTable({ issues }: { issues: QualityIssue[] }) {
  if (issues.length === 0) return <p className="text-sm text-moss">No problems found.</p>;
  return (
    <div className="max-h-[320px] overflow-y-auto rounded-[var(--radius-control)] border border-grout-soft">
      <Table caption="Data quality issues">
        <thead>
          <tr>
            <Th>Row</Th>
            <Th>Column</Th>
            <Th>Problem</Th>
            <Th>Value</Th>
          </tr>
        </thead>
        <tbody>
          {issues.slice(0, 300).map((i, idx) => (
            <tr key={idx}>
              <Td className="num">{i.row_number ?? "–"}</Td>
              <Td>{i.field ?? "–"}</Td>
              <Td>
                <Badge tone={i.severity === "error" ? "critical" : i.severity === "warning" ? "watch" : "neutral"} className="mr-2">
                  {i.severity === "error" ? "Row skipped" : i.severity === "warning" ? "Check" : "Note"}
                </Badge>
                {i.message}
              </Td>
              <Td className="max-w-[160px] truncate text-ink-faint">{i.raw_value ?? ""}</Td>
            </tr>
          ))}
        </tbody>
      </Table>
    </div>
  );
}

function Importer({ onImported }: { onImported: () => void }) {
  const toast = useToast();
  const templates = useApi<Record<ImportKind, ImportTemplateField[]>>("imports/templates");
  const [kind, setKind] = useState<ImportKind>("sales");
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<ImportPreview | null>(null);
  const [mapping, setMapping] = useState<Record<string, string>>({});
  const [corrections, setCorrections] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<"preview" | "import" | null>(null);
  const [dragging, setDragging] = useState(false);
  const input = useRef<HTMLInputElement>(null);

  function reset() {
    setFile(null);
    setPreview(null);
    setMapping({});
    setError(null);
    if (input.current) input.current.value = "";
  }

  function form(withMapping: boolean) {
    const fd = new FormData();
    fd.set("kind", kind);
    fd.set("file", file as File);
    const chosen = Object.fromEntries(Object.entries(mapping).filter(([, v]) => v));
    if (withMapping && Object.keys(chosen).length) fd.set("column_mapping", JSON.stringify(chosen));
    return fd;
  }

  async function check(f: File | null = file, withMapping = false) {
    if (!f) return;
    setBusy("preview");
    setError(null);
    try {
      const fd = new FormData();
      fd.set("kind", kind);
      fd.set("file", f);
      const chosen = Object.fromEntries(Object.entries(mapping).filter(([, v]) => v));
      if (withMapping && Object.keys(chosen).length) fd.set("column_mapping", JSON.stringify(chosen));
      const p = await apiSend<ImportPreview>("POST", "imports/preview", fd);
      setPreview(p);
      setMapping(Object.fromEntries(Object.entries(p.column_mapping).map(([k, v]) => [k, v ?? ""])));
    } catch (err) {
      setPreview(null);
      setError(err instanceof ApiError ? err.message : "The file could not be checked.");
    } finally {
      setBusy(null);
    }
  }

  function accept(f: File | undefined) {
    setError(null);
    setPreview(null);
    if (!f) return;
    if (!/\.(csv|xlsx)$/i.test(f.name)) return setError("Use a .csv or .xlsx file.");
    if (f.size > MAX_MB * 1024 * 1024) return setError(`The file is larger than ${MAX_MB} MB. Split it into smaller files.`);
    setFile(f);
    void check(f);
  }

  async function runImport() {
    if (!file) return;
    setBusy("import");
    setError(null);
    try {
      const fd = form(true);
      if (kind === "inventory_snapshots" && corrections) fd.set("apply_corrections", "true");
      const job = await apiSend<ImportJob>("POST", "imports/upload", fd);
      toast(`Imported ${qty(job.accepted_rows)} of ${qty(job.row_count)} rows from ${job.filename}`);
      reset();
      onImported();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "The import did not complete.");
    } finally {
      setBusy(null);
    }
  }

  const fields = templates.data?.[kind] ?? [];
  const blocking = preview ? preview.missing_required.filter((f) => !mapping[f]) : [];

  return (
    <Panel>
      <div className="flex flex-col gap-8">
        <Step n={1} title="Choose what you are importing" done={file !== null}>
          <div className="flex flex-col gap-4">
            <div className="max-w-sm">
              <Field label="Type of data" hint={KINDS.find((k) => k.value === kind)?.help}>
                {(id) => (
                  <Select
                    id={id}
                    value={kind}
                    onChange={(e) => {
                      setKind(e.target.value as ImportKind);
                      reset();
                    }}
                  >
                    {KINDS.map((k) => (
                      <option key={k.value} value={k.value}>
                        {k.label}
                      </option>
                    ))}
                  </Select>
                )}
              </Field>
            </div>
            <div
              onDragOver={(e: DragEvent) => {
                e.preventDefault();
                setDragging(true);
              }}
              onDragLeave={() => setDragging(false)}
              onDrop={(e: DragEvent) => {
                e.preventDefault();
                setDragging(false);
                accept(e.dataTransfer.files[0]);
              }}
              className={clsx(
                "flex flex-col items-start gap-3 rounded-[var(--radius-panel)] border-2 border-dashed px-5 py-6 sm:flex-row sm:items-center",
                dragging ? "border-cobalt bg-cobalt-pale/40" : "border-grout",
              )}
            >
              <FileSpreadsheet className="size-8 text-ink-faint" aria-hidden />
              <div className="flex-1">
                <p className="font-medium">{file ? file.name : "Drop a CSV or Excel file here"}</p>
                <p className="text-[13px] text-ink-faint">
                  {file ? `${(file.size / 1024).toFixed(0)} KB` : `Up to ${MAX_MB} MB. The first row should hold column names.`}
                </p>
              </div>
              <input
                ref={input}
                type="file"
                accept=".csv,.xlsx,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                className="sr-only"
                id="import-file"
                onChange={(e: ChangeEvent<HTMLInputElement>) => accept(e.target.files?.[0])}
              />
              <Button onClick={() => input.current?.click()}>
                <Upload className="size-4" aria-hidden />
                {file ? "Choose another file" : "Choose file"}
              </Button>
            </div>
          </div>
        </Step>

        <Step n={2} title="Check the columns and data" done={preview !== null && blocking.length === 0}>
          {busy === "preview" && <Loading label="Checking the file" />}
          {!preview && busy !== "preview" && <p className="text-sm text-ink-faint">Your file is checked here before anything is saved.</p>}
          {preview && (
            <div className="flex flex-col gap-5">
              <p className="text-[14.5px]">
                <span className="cond num mr-2 text-[28px] font-[720]">{Math.round(preview.quality_score)}%</span>
                of {qty(preview.row_count)} rows passed the checks.
              </p>
              <div>
                <p className="mb-2 text-[13px] text-ink-soft">Match each field to a column in your file. We guessed from the column names.</p>
                <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
                  {fields.map((f) => (
                    <Field key={f.field} label={`${f.field.replace(/_/g, " ")}${f.required ? "" : " (optional)"}`}>
                      {(id) => (
                        <Select
                          id={id}
                          value={mapping[f.field] ?? ""}
                          onChange={(e) => setMapping((m) => ({ ...m, [f.field]: e.target.value }))}
                          className={clsx(f.required && !mapping[f.field] && "border-brick")}
                        >
                          <option value="">Not in this file</option>
                          {preview.detected_columns.map((c) => (
                            <option key={c} value={c}>
                              {c}
                            </option>
                          ))}
                        </Select>
                      )}
                    </Field>
                  ))}
                </div>
                <Button size="sm" className="mt-3" onClick={() => check(file, true)} busy={busy === "preview"}>
                  Check again with these columns
                </Button>
              </div>
              <IssueTable issues={preview.issues} />
            </div>
          )}
        </Step>

        <Step n={3} title="Import">
          {kind === "inventory_snapshots" && (
            <label className="mb-3 flex items-start gap-2 text-sm text-ink-soft">
              <input type="checkbox" className="mt-0.5 size-4 accent-cobalt" checked={corrections} onChange={(e) => setCorrections(e.target.checked)} />
              Where a count differs from the recorded stock, add a correction to the ledger so stock matches the count.
            </label>
          )}
          {blocking.length > 0 && <p className="mb-3 text-sm text-brick">Match these required fields first: {blocking.join(", ")}.</p>}
          {error && (
            <div className="mb-3">
              <ErrorNote error={new Error(error)} />
            </div>
          )}
          <div className="flex gap-2">
            <Button variant="primary" onClick={runImport} busy={busy === "import"} disabled={!preview || blocking.length > 0 || busy !== null}>
              Import {preview ? `${qty(preview.row_count)} rows` : ""}
            </Button>
            {file && (
              <Button variant="quiet" onClick={reset}>
                Start over
              </Button>
            )}
          </div>
          <p className="mt-3 text-[12.5px] text-ink-faint">
            Rows with errors are skipped and listed in the import report. Importing the same file twice is refused.
          </p>
        </Step>
      </div>
    </Panel>
  );
}

export default function ImportsPage() {
  const canImport = useCan("manager");
  const jobs = useApi<ImportJob[]>("imports?limit=30");
  const [open, setOpen] = useState<string | null>(null);
  return (
    <>
      <PageHeader
        title="Data imports"
        lede="Bring in products, sales, stock counts and purchases from your POS or spreadsheets. Each file is checked for missing values, duplicates, bad dates and prices before it is saved."
      />
      <div className="flex flex-col gap-8">
        {canImport ? (
          <Importer onImported={() => jobs.mutate()} />
        ) : (
          <Panel>
            <p className="text-sm text-ink-soft">Only managers and owners can import data. You can still view past imports below.</p>
          </Panel>
        )}
        <Panel title="Past imports" flush>
          {jobs.error && (
            <div className="p-5">
              <ErrorNote error={jobs.error} />
            </div>
          )}
          {!jobs.data && !jobs.error && <Loading />}
          {jobs.data && jobs.data.length === 0 && <Empty title="No imports yet">Your first import will be listed here with its quality report.</Empty>}
          {jobs.data && jobs.data.length > 0 && (
            <Table caption="Past imports">
              <thead>
                <tr>
                  <Th>File</Th>
                  <Th>Type</Th>
                  <Th>When</Th>
                  <Th align="right">Rows imported</Th>
                  <Th align="right">Quality</Th>
                  <Th>Status</Th>
                </tr>
              </thead>
              <tbody>
                {jobs.data.map((j) => (
                  <tr key={j.id}>
                    <Td>
                      <button className="text-left font-medium hover:text-cobalt" onClick={() => setOpen(j.id)}>
                        {j.filename}
                      </button>
                    </Td>
                    <Td>{KINDS.find((k) => k.value === j.kind)?.label ?? j.kind}</Td>
                    <Td className="text-ink-soft">{dateTime(j.created_at)}</Td>
                    <Td align="right">
                      {qty(j.accepted_rows)} of {qty(j.row_count)}
                    </Td>
                    <Td align="right">{j.quality_score === null ? "–" : `${Math.round(j.quality_score)}%`}</Td>
                    <Td>
                      <Badge tone={j.status === "completed" ? "healthy" : j.status === "failed" ? "critical" : toneFor("medium")}>{j.status}</Badge>
                    </Td>
                  </tr>
                ))}
              </tbody>
            </Table>
          )}
        </Panel>
      </div>
      <JobDialog id={open} onClose={() => setOpen(null)} />
    </>
  );
}

function JobDialog({ id, onClose }: { id: string | null; onClose: () => void }) {
  const job = useApi<ImportJobDetail>(id ? `imports/${id}` : null);
  return (
    <Dialog open={id !== null} onClose={onClose} title={job.data?.filename ?? "Import report"} wide>
      {job.error && <ErrorNote error={job.error} />}
      {!job.data && !job.error && <Loading />}
      {job.data && (
        <div className="flex flex-col gap-4">
          <p className="text-sm text-ink-soft">
            {qty(job.data.accepted_rows)} rows imported, {qty(job.data.rejected_rows)} skipped.
            {job.data.error ? ` ${job.data.error}` : ""}
          </p>
          {job.data.summary && (
            <dl className="num grid grid-cols-2 gap-x-6 gap-y-1 text-[13px] sm:grid-cols-3">
              {Object.entries(job.data.summary).map(([k, v]) => (
                <div key={k} className="flex justify-between gap-3 border-b border-grout-soft py-1">
                  <dt className="text-ink-faint">{k.replace(/_/g, " ")}</dt>
                  <dd>{typeof v === "number" ? qty(v) : typeof v === "object" ? JSON.stringify(v) : String(v)}</dd>
                </div>
              ))}
            </dl>
          )}
          <IssueTable issues={job.data.issues} />
        </div>
      )}
    </Dialog>
  );
}
