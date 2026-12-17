const LOCALE = "en-LK";

export function money(value: number | string | null | undefined, currency = "LKR", compact = true): string {
  if (value === null || value === undefined || value === "") return "–";
  const n = Number(value);
  if (!Number.isFinite(n)) return "–";
  if (compact && Math.abs(n) >= 100_000) {
    const units: Array<[number, string]> = [
      [1e9, "bn"],
      [1e6, "M"],
      [1e3, "k"],
    ];
    for (const [size, suffix] of units) {
      if (Math.abs(n) >= size) return `${currency} ${(n / size).toLocaleString(LOCALE, { maximumFractionDigits: n / size >= 100 ? 0 : 1 })}${suffix}`;
    }
  }
  return `${currency} ${n.toLocaleString(LOCALE, { maximumFractionDigits: 0 })}`;
}

export function qty(value: number | string | null | undefined, digits?: number): string {
  if (value === null || value === undefined || value === "") return "–";
  const n = Number(value);
  if (!Number.isFinite(n)) return "–";
  const d = digits ?? (Math.abs(n) < 10 && !Number.isInteger(n) ? 1 : 0);
  const rounded = Number(n.toFixed(d)) || 0; // `|| 0` turns -0 into 0
  return rounded.toLocaleString(LOCALE, { maximumFractionDigits: d });
}

export function pct(value: number | null | undefined, digits = 0): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "–";
  return `${(value * 100).toFixed(digits)}%`;
}

export function days(value: number | null | undefined): string {
  if (value === null || value === undefined) return "No recent sales";
  if (value <= 0) return "Out of stock";
  if (value < 1) return "Under a day";
  if (value > 365) return "Over a year";
  return `${Math.round(value)} ${Math.round(value) === 1 ? "day" : "days"}`;
}

export function shortDate(iso: string | null | undefined): string {
  if (!iso) return "–";
  const d = new Date(iso.length === 10 ? `${iso}T00:00:00` : iso);
  return d.toLocaleDateString(LOCALE, { day: "numeric", month: "short" });
}

export function longDate(iso: string | null | undefined): string {
  if (!iso) return "–";
  const d = new Date(iso.length === 10 ? `${iso}T00:00:00` : iso);
  return d.toLocaleDateString(LOCALE, { weekday: "short", day: "numeric", month: "short", year: "numeric" });
}

export function dateTime(iso: string | null | undefined): string {
  if (!iso) return "–";
  return new Date(iso).toLocaleString(LOCALE, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}

export function relative(iso: string | null | undefined): string {
  if (!iso) return "never";
  const diff = (Date.now() - new Date(iso).getTime()) / 1000;
  if (diff < 60) return "just now";
  if (diff < 3600) return `${Math.round(diff / 60)} min ago`;
  if (diff < 86400) return `${Math.round(diff / 3600)} h ago`;
  return `${Math.round(diff / 86400)} days ago`;
}

/** Branch names arrive as "COL · Colombo Main"; show the readable part. */
export function branchLabel(name: string): string {
  const parts = name.split(" · ");
  return parts.length > 1 ? parts.slice(1).join(" ") : name;
}
