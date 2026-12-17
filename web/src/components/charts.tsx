"use client";

import { Area, AreaChart, Bar, BarChart, CartesianGrid, ComposedChart, Line, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { money, qty, shortDate } from "@/lib/format";

const AXIS = { fontSize: 12, fill: "#75838c" };
const GRID = "#dfe4e1";

function compactNumber(v: number) {
  if (Math.abs(v) >= 1e6) return `${(v / 1e6).toFixed(v >= 1e7 ? 0 : 1)}M`;
  if (Math.abs(v) >= 1e3) return `${(v / 1e3).toFixed(0)}k`;
  return `${v}`;
}

function TooltipBox({ title, rows }: { title: string; rows: Array<[string, string]> }) {
  return (
    <div className="rounded-[var(--radius-control)] border border-grout bg-glaze px-3 py-2 text-[13px] shadow-sm">
      <p className="mb-1 font-semibold">{title}</p>
      {rows.map(([k, v]) => (
        <p key={k} className="num flex justify-between gap-6 text-ink-soft">
          <span>{k}</span>
          <span className="text-ink">{v}</span>
        </p>
      ))}
    </div>
  );
}

export function SalesTrend({ data, currency }: { data: Array<{ date: string; value: number }>; currency: string }) {
  return (
    <ResponsiveContainer width="100%" height={240}>
      <AreaChart data={data} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
        <defs>
          <linearGradient id="sales-fill" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#1f4fd1" stopOpacity={0.18} />
            <stop offset="100%" stopColor="#1f4fd1" stopOpacity={0} />
          </linearGradient>
        </defs>
        <CartesianGrid stroke={GRID} vertical={false} />
        <XAxis dataKey="date" tickFormatter={shortDate} tick={AXIS} tickLine={false} axisLine={false} minTickGap={40} />
        <YAxis tickFormatter={compactNumber} tick={AXIS} tickLine={false} axisLine={false} width={44} />
        <Tooltip
          cursor={{ stroke: "#75838c", strokeDasharray: "3 3" }}
          content={({ active, payload }) =>
            active && payload?.length ? (
              <TooltipBox title={shortDate(String(payload[0].payload.date))} rows={[["Sales", money(Number(payload[0].value), currency, false)]]} />
            ) : null
          }
        />
        <Area type="monotone" dataKey="value" stroke="#1f4fd1" strokeWidth={1.8} fill="url(#sales-fill)" />
      </AreaChart>
    </ResponsiveContainer>
  );
}

export function CategoryBars({ data, currency }: { data: Array<{ category: string; value: number }>; currency: string }) {
  return (
    <ResponsiveContainer width="100%" height={Math.max(160, data.length * 30)}>
      <BarChart data={data} layout="vertical" margin={{ top: 0, right: 12, bottom: 0, left: 0 }} barCategoryGap={6}>
        <XAxis type="number" dataKey="value" hide />
        <YAxis type="category" dataKey="category" tick={{ ...AXIS, fill: "#4a5862" }} tickLine={false} axisLine={false} width={130} />
        <Tooltip
          cursor={{ fill: "#edf0ee" }}
          content={({ active, payload }) =>
            active && payload?.length ? (
              <TooltipBox title={String(payload[0].payload.category)} rows={[["Sales", money(Number(payload[0].value), currency, false)]]} />
            ) : null
          }
        />
        <Bar dataKey="value" fill="#1c2730" radius={[0, 3, 3, 0]} />
      </BarChart>
    </ResponsiveContainer>
  );
}

type BandPoint = { date: string; actual?: number; p10?: number; p50?: number; p90?: number; band?: [number, number] };

/** History as a line, forecast as P50 with a shaded P10–P90 band. */
export function ForecastChart({
  history,
  forecast,
  unit,
}: {
  history: Array<{ date: string; value: number }>;
  forecast: Array<{ date: string; p10: number; p50: number; p90: number }>;
  unit: string;
}) {
  const data: BandPoint[] = [
    ...history.map((h) => ({ date: h.date, actual: h.value })),
    ...forecast.map((f) => ({ date: f.date, p10: f.p10, p50: f.p50, p90: f.p90, band: [f.p10, f.p90] as [number, number] })),
  ];
  const split = forecast[0]?.date;
  return (
    <ResponsiveContainer width="100%" height={300}>
      <ComposedChart data={data} margin={{ top: 12, right: 8, bottom: 0, left: 0 }}>
        <CartesianGrid stroke={GRID} vertical={false} />
        <XAxis dataKey="date" tickFormatter={shortDate} tick={AXIS} tickLine={false} axisLine={false} minTickGap={36} />
        <YAxis tick={AXIS} tickLine={false} axisLine={false} width={40} tickFormatter={compactNumber} />
        <Tooltip
          content={({ active, payload }) => {
            if (!active || !payload?.length) return null;
            const p = payload[0].payload as BandPoint;
            const rows: Array<[string, string]> =
              p.actual !== undefined
                ? [["Sold", `${qty(p.actual)} ${unit}`]]
                : [
                    ["Most likely", `${qty(p.p50)} ${unit}`],
                    ["Likely range", `${qty(p.p10)} to ${qty(p.p90)}`],
                  ];
            return <TooltipBox title={shortDate(p.date)} rows={rows} />;
          }}
        />
        {split && (
          <ReferenceLine
            x={split}
            stroke="#75838c"
            strokeDasharray="4 4"
            label={{ value: "Today", position: "insideTopLeft", fontSize: 12, fill: "#4a5862" }}
          />
        )}
        <Area dataKey="band" stroke="none" fill="#1f4fd1" fillOpacity={0.14} isAnimationActive={false} />
        <Line dataKey="actual" stroke="#1c2730" strokeWidth={1.4} dot={false} isAnimationActive={false} />
        <Line dataKey="p50" stroke="#1f4fd1" strokeWidth={2} dot={false} isAnimationActive={false} />
      </ComposedChart>
    </ResponsiveContainer>
  );
}
