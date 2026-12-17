export function money(value: number | null | undefined, currency = "LKR"): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "–";
  const abs = Math.abs(value);
  if (abs >= 1e9) return `${currency} ${(value / 1e9).toFixed(1)}bn`;
  if (abs >= 1e6) return `${currency} ${(value / 1e6).toFixed(1)}M`;
  if (abs >= 1e5) return `${currency} ${(value / 1e3).toFixed(0)}k`;
  return `${currency} ${Math.round(value).toLocaleString("en-LK")}`;
}

export function qty(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "–";
  const d = Math.abs(value) < 10 && !Number.isInteger(value) ? 1 : 0;
  return (Number(value.toFixed(d)) || 0).toLocaleString("en-LK");
}

export function lasts(days: number | null, stock: number): string {
  if (stock <= 0) return "Out of stock";
  if (days === null) return "No recent sales";
  if (days < 1) return "Under a day";
  return `${Math.round(days)} days left`;
}
