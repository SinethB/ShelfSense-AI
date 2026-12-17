"use client";

import clsx from "clsx";
import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { days, money, qty } from "@/lib/format";
import type { Balance } from "@/lib/types";

export type CoverState = "out" | "critical" | "watch" | "healthy" | "excess" | "idle";

export const STATES: Array<{ key: CoverState; label: string; color: string; describe: string }> = [
  { key: "out", label: "Out of stock", color: "#c0392b", describe: "Nothing left on the shelf" },
  { key: "critical", label: "Under a week", color: "#e0857a", describe: "Less than 7 days of cover" },
  { key: "watch", label: "Under two weeks", color: "#d9a33a", describe: "7 to 14 days of cover" },
  { key: "healthy", label: "Healthy", color: "#2e7d5b", describe: "14 to 90 days of cover" },
  { key: "excess", label: "Overstocked", color: "#8fa8e8", describe: "More than 90 days of cover" },
  { key: "idle", label: "Not selling", color: "#b9c1bd", describe: "Stock with no recent sales" },
];
const COLOR = Object.fromEntries(STATES.map((s) => [s.key, s.color])) as Record<CoverState, string>;

export function coverState(b: Pick<Balance, "quantity" | "days_of_cover">): CoverState {
  if (b.quantity <= 0) return "out";
  if (b.days_of_cover === null) return "idle";
  if (b.days_of_cover < 7) return "critical";
  if (b.days_of_cover < 14) return "watch";
  if (b.days_of_cover <= 90) return "healthy";
  return "excess";
}

type Group = { code: string; name: string; tiles: Balance[] };

export function ShelfWall({ balances, branchNames, currency }: { balances: Balance[]; branchNames: Record<string, string>; currency: string }) {
  const [focus, setFocus] = useState<CoverState | null>(null);
  const [selected, setSelected] = useState<Balance | null>(null);
  const [laying, setLaying] = useState(true);

  useEffect(() => {
    const t = setTimeout(() => setLaying(false), 1400);
    return () => clearTimeout(t);
  }, []);

  const groups = useMemo<Group[]>(() => {
    const byBranch = new Map<string, Balance[]>();
    for (const b of balances) byBranch.set(b.branch_code, [...(byBranch.get(b.branch_code) ?? []), b]);
    return [...byBranch.entries()]
      .sort(([a], [b]) => a.localeCompare(b))
      .map(([code, tiles]) => ({
        code,
        name: branchNames[code] ?? code,
        tiles: tiles.sort((a, b) => (a.category ?? "").localeCompare(b.category ?? "") || a.sku.localeCompare(b.sku)),
      }));
  }, [balances, branchNames]);

  const counts = useMemo(() => {
    const c = Object.fromEntries(STATES.map((s) => [s.key, 0])) as Record<CoverState, number>;
    for (const b of balances) c[coverState(b)] += 1;
    return c;
  }, [balances]);

  return (
    <div>
      <div className="mb-4 flex flex-wrap gap-x-1 gap-y-1" role="group" aria-label="Highlight tiles by stock state">
        {STATES.map((s) => (
          <button
            key={s.key}
            onClick={() => setFocus(focus === s.key ? null : s.key)}
            aria-pressed={focus === s.key}
            title={s.describe}
            className={clsx(
              "flex h-8 items-center gap-2 rounded-full border px-3 text-[13px] transition-colors",
              focus === s.key ? "border-ink bg-ink text-glaze" : "border-transparent text-ink-soft hover:border-grout",
            )}
          >
            <span className="size-3 rounded-[2px]" style={{ background: s.color }} aria-hidden />
            {s.label}
            <span className="num font-semibold">{counts[s.key]}</span>
          </button>
        ))}
      </div>

      <div className="flex flex-col gap-5">
        {groups.map((g, gi) => (
          <div key={g.code} className="grid gap-x-5 gap-y-2 md:grid-cols-[140px_1fr]">
            <div>
              <p className="semi-cond text-[16px] font-[650]">{g.name}</p>
              <p className="text-[12.5px] text-ink-faint">{g.tiles.length} products</p>
            </div>
            <div
              className={clsx("shelf-wall", laying && "is-laying")}
              style={{ gridTemplateColumns: "repeat(auto-fill, minmax(17px, 1fr))" }}
              role="list"
              aria-label={`${g.name} stock`}
            >
              {g.tiles.map((b, i) => {
                const state = coverState(b);
                const dim = focus !== null && focus !== state;
                return (
                  <button
                    key={`${b.product_id}-${b.branch_id}`}
                    role="listitem"
                    className="shelf-tile"
                    style={{
                      background: COLOR[state],
                      opacity: dim ? 0.18 : 1,
                      ["--row" as string]: gi * 3 + Math.floor(i / 40),
                    }}
                    aria-label={`${b.sku} ${b.name}, ${g.name}: ${qty(b.quantity)} in stock, ${days(b.days_of_cover)}`}
                    title={`${b.sku}: ${days(b.days_of_cover).toLowerCase()}`}
                    onClick={() => setSelected(b)}
                  />
                );
              })}
            </div>
          </div>
        ))}
      </div>

      <div className="mt-5 min-h-[76px] rounded-[var(--radius-control)] border border-dashed border-grout px-4 py-3" aria-live="polite">
        {selected ? (
          <div className="flex flex-wrap items-center gap-x-8 gap-y-2">
            <div className="min-w-[220px]">
              <p className="font-semibold">{selected.name}</p>
              <p className="text-[13px] text-ink-faint">
                {selected.sku} at {branchNames[selected.branch_code] ?? selected.branch_code}
                {selected.category ? `, ${selected.category}` : ""}
              </p>
            </div>
            <Stat label="In stock" value={qty(selected.quantity)} />
            <Stat label="Selling per day" value={qty(selected.avg_daily_demand, 1)} />
            <Stat label="Lasts" value={days(selected.days_of_cover)} />
            <Stat label="Stock value" value={money(selected.stock_value, currency)} />
            <Link
              href={`/forecasts?product=${selected.product_id}&branch=${selected.branch_id}`}
              className="ml-auto text-[14px] font-medium text-cobalt hover:underline"
            >
              Open forecast
            </Link>
          </div>
        ) : (
          <p className="pt-3 text-[13.5px] text-ink-faint">Each tile is one product at one branch. Select a tile to see its stock and how long it will last.</p>
        )}
      </div>
    </div>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <p className="text-[12px] text-ink-faint">{label}</p>
      <p className="num font-semibold">{value}</p>
    </div>
  );
}
