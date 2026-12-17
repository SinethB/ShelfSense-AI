"use client";

import clsx from "clsx";
import { Loader2, X } from "lucide-react";
import {
  type ButtonHTMLAttributes,
  createContext,
  type InputHTMLAttributes,
  type ReactNode,
  type SelectHTMLAttributes,
  useCallback,
  useContext,
  useEffect,
  useId,
  useRef,
  useState,
} from "react";
import type { ApiError } from "@/lib/api";

/* ---------------------------------------------------------------- buttons */

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "quiet" | "danger";
  size?: "sm" | "md";
  busy?: boolean;
};

export function Button({ variant = "secondary", size = "md", busy, className, children, disabled, ...rest }: ButtonProps) {
  return (
    <button
      {...rest}
      disabled={disabled || busy}
      aria-busy={busy || undefined}
      className={clsx(
        "inline-flex items-center justify-center gap-2 rounded-[var(--radius-control)] font-medium whitespace-nowrap transition-colors disabled:cursor-not-allowed disabled:opacity-55",
        size === "sm" ? "h-8 px-3 text-[13px]" : "h-10 px-4 text-sm",
        variant === "primary" && "bg-cobalt text-white hover:bg-cobalt-deep",
        variant === "secondary" && "border border-grout bg-glaze text-ink hover:border-ink-faint",
        variant === "quiet" && "text-ink-soft hover:bg-grout-soft hover:text-ink",
        variant === "danger" && "border border-brick/40 bg-glaze text-brick hover:bg-brick-pale",
        className,
      )}
    >
      {busy && <Loader2 className="size-4 animate-spin" aria-hidden />}
      {children}
    </button>
  );
}

/* ---------------------------------------------------------------- status */

const TONES = {
  critical: "bg-brick-pale text-brick",
  high: "bg-brick-pale text-brick",
  medium: "bg-ochre-pale text-[#8a5c08]",
  watch: "bg-ochre-pale text-[#8a5c08]",
  low: "bg-moss-pale text-moss",
  healthy: "bg-moss-pale text-moss",
  info: "bg-cobalt-pale text-cobalt-deep",
  neutral: "bg-grout-soft text-ink-soft",
} as const;
export type Tone = keyof typeof TONES;

export function Badge({ tone = "neutral", children, className }: { tone?: Tone; children: ReactNode; className?: string }) {
  return (
    <span className={clsx("inline-flex items-center rounded-full px-2 py-0.5 text-[12px] font-medium whitespace-nowrap", TONES[tone], className)}>
      {children}
    </span>
  );
}

export function toneFor(level: string): Tone {
  return (level in TONES ? level : "neutral") as Tone;
}

/* ---------------------------------------------------------------- layout */

export function PageHeader({ title, lede, actions }: { title: string; lede?: ReactNode; actions?: ReactNode }) {
  return (
    <header className="mb-7 flex flex-wrap items-end justify-between gap-4">
      <div className="max-w-[62ch]">
        <h1 className="cond text-[40px] leading-[1.02] font-[750] tracking-[-0.01em] text-ink sm:text-[46px]">{title}</h1>
        {lede && <p className="mt-2 text-[15px] text-ink-soft">{lede}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </header>
  );
}

export function Panel({
  title,
  aside,
  children,
  className,
  flush,
}: {
  title?: ReactNode;
  aside?: ReactNode;
  children: ReactNode;
  className?: string;
  flush?: boolean;
}) {
  return (
    <section className={clsx("rounded-[var(--radius-panel)] border border-grout bg-glaze", className)}>
      {(title || aside) && (
        <div className="flex items-center justify-between gap-3 border-b border-grout-soft px-5 py-3.5">
          {title && <h2 className="semi-cond text-[17px] font-[650] text-ink">{title}</h2>}
          {aside}
        </div>
      )}
      <div className={flush ? "" : "p-5"}>{children}</div>
    </section>
  );
}

export function Empty({ title, children, action }: { title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-start gap-2 px-5 py-10">
      <p className="semi-cond text-[17px] font-[650]">{title}</p>
      {children && <p className="max-w-[56ch] text-sm text-ink-soft">{children}</p>}
      {action && <div className="mt-2">{action}</div>}
    </div>
  );
}

export function ErrorNote({ error, retry }: { error: ApiError | Error; retry?: () => void }) {
  const requestId = "requestId" in error ? (error as ApiError).requestId : undefined;
  return (
    <div
      role="alert"
      className="flex flex-wrap items-center justify-between gap-3 rounded-[var(--radius-control)] border border-brick/30 bg-brick-pale/60 px-4 py-3 text-sm text-ink"
    >
      <span>
        {error.message}
        {requestId && <span className="ml-2 text-ink-faint">Reference {requestId.slice(0, 8)}</span>}
      </span>
      {retry && (
        <Button size="sm" onClick={retry}>
          Try again
        </Button>
      )}
    </div>
  );
}

export function Skeleton({ className }: { className?: string }) {
  return <div aria-hidden className={clsx("animate-pulse rounded-[var(--radius-control)] bg-grout-soft", className)} />;
}

export function Loading({ label = "Loading" }: { label?: string }) {
  return (
    <div role="status" className="flex items-center gap-2 px-5 py-8 text-sm text-ink-faint">
      <Loader2 className="size-4 animate-spin" aria-hidden />
      {label}
    </div>
  );
}

/* ---------------------------------------------------------------- forms */

export function Field({ label, hint, children }: { label: string; hint?: string; children: (id: string) => ReactNode }) {
  const id = useId();
  return (
    <div className="flex flex-col gap-1.5">
      <label htmlFor={id} className="text-[13px] font-medium text-ink-soft">
        {label}
      </label>
      {children(id)}
      {hint && <p className="text-[12px] text-ink-faint">{hint}</p>}
    </div>
  );
}

const control =
  "h-10 rounded-[var(--radius-control)] border border-grout bg-glaze px-3 text-sm text-ink placeholder:text-ink-faint focus:border-cobalt focus:outline-none focus-visible:outline-2 focus-visible:outline-cobalt";

export function Input(props: InputHTMLAttributes<HTMLInputElement>) {
  return <input {...props} className={clsx(control, !props.className?.match(/\bw-/) && "w-full", props.className)} />;
}

export function Select({ className, children, ...rest }: SelectHTMLAttributes<HTMLSelectElement>) {
  return (
    <select {...rest} className={clsx(control, "pr-8", !className?.match(/\bw-/) && "w-full", className)}>
      {children}
    </select>
  );
}

/** Segmented control for a handful of mutually exclusive filters. */
export function Segmented<T extends string>({
  value,
  onChange,
  options,
  label,
}: {
  value: T;
  onChange: (v: T) => void;
  options: Array<{ value: T; label: string }>;
  label: string;
}) {
  return (
    <div role="radiogroup" aria-label={label} className="inline-flex rounded-[var(--radius-control)] border border-grout bg-glaze p-0.5">
      {options.map((o) => (
        <button
          key={o.value}
          role="radio"
          aria-checked={value === o.value}
          onClick={() => onChange(o.value)}
          className={clsx(
            "h-8 rounded-[4px] px-3 text-[13px] font-medium transition-colors",
            value === o.value ? "bg-ink text-glaze" : "text-ink-soft hover:text-ink",
          )}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

/* ---------------------------------------------------------------- dialog */

export function Dialog({ open, onClose, title, children, wide }: { open: boolean; onClose: () => void; title: string; children: ReactNode; wide?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    if (open && !el.open) el.showModal();
    if (!open && el.open) el.close();
  }, [open]);
  return (
    <dialog
      ref={ref}
      onClose={onClose}
      onClick={(e) => e.target === ref.current && onClose()}
      className={clsx("m-auto w-[calc(100%-2rem)] rounded-[var(--radius-panel)] border border-grout bg-glaze p-0 text-ink", wide ? "max-w-3xl" : "max-w-lg")}
    >
      {open && (
        <div>
          <div className="flex items-center justify-between border-b border-grout-soft px-5 py-3.5">
            <h2 className="semi-cond text-[18px] font-[650]">{title}</h2>
            <Button variant="quiet" size="sm" onClick={onClose} aria-label="Close">
              <X className="size-4" aria-hidden />
            </Button>
          </div>
          <div className="p-5">{children}</div>
        </div>
      )}
    </dialog>
  );
}

/* ---------------------------------------------------------------- toasts */

type Toast = { id: number; text: string; tone: "ok" | "error" };
const ToastContext = createContext<(text: string, tone?: Toast["tone"]) => void>(() => {});

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const push = useCallback((text: string, tone: Toast["tone"] = "ok") => {
    const id = Date.now() + Math.random();
    setToasts((t) => [...t, { id, text, tone }]);
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), 4200);
  }, []);
  return (
    <ToastContext value={push}>
      {children}
      <div aria-live="polite" className="pointer-events-none fixed right-4 bottom-4 z-50 flex flex-col gap-2">
        {toasts.map((t) => (
          <div
            key={t.id}
            className={clsx(
              "pointer-events-auto max-w-sm rounded-[var(--radius-control)] px-4 py-3 text-sm",
              t.tone === "ok" ? "bg-ink text-glaze" : "bg-brick text-white",
            )}
          >
            {t.text}
          </div>
        ))}
      </div>
    </ToastContext>
  );
}

export function useToast() {
  return useContext(ToastContext);
}

/* ---------------------------------------------------------------- tables */

export function Table({ children, caption }: { children: ReactNode; caption?: string }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse text-left text-sm">
        {caption && <caption className="sr-only">{caption}</caption>}
        {children}
      </table>
    </div>
  );
}

export function Th({ children, align = "left", className }: { children?: ReactNode; align?: "left" | "right"; className?: string }) {
  return (
    <th
      scope="col"
      className={clsx("border-b border-grout px-4 py-2.5 text-[12.5px] font-medium text-ink-faint", align === "right" && "text-right", className)}
    >
      {children}
    </th>
  );
}

export function Td({ children, align = "left", className }: { children?: ReactNode; align?: "left" | "right"; className?: string }) {
  return <td className={clsx("border-b border-grout-soft px-4 py-2.5 align-middle", align === "right" && "num text-right", className)}>{children}</td>;
}

export function Pager({ total, limit, offset, onChange }: { total: number; limit: number; offset: number; onChange: (offset: number) => void }) {
  if (total <= limit) return null;
  const end = Math.min(total, offset + limit);
  return (
    <div className="flex items-center justify-between gap-3 px-4 py-3 text-[13px] text-ink-soft">
      <span className="num">
        {offset + 1}–{end} of {total}
      </span>
      <div className="flex gap-2">
        <Button size="sm" disabled={offset === 0} onClick={() => onChange(Math.max(0, offset - limit))}>
          Previous
        </Button>
        <Button size="sm" disabled={end >= total} onClick={() => onChange(offset + limit)}>
          Next
        </Button>
      </div>
    </div>
  );
}
