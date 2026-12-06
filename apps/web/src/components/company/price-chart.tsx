"use client";

import type { Price } from "@finura/shared-types";
import { cn } from "cn";
import { type KeyboardEvent, type PointerEvent, useId, useState } from "react";

import { Button } from "@/components/ui/button";
import { chartPrices, priceRange } from "@/lib/analysis";
import { formatDate, formatDecimal } from "@/lib/format";

/** Rows to fetch for a chart: about five years of trading days, so every range has data. */
export const PRICE_HISTORY_ROWS = 1300;

const WIDTH = 800;
const HEIGHT = 220;
const PAD_Y = 12;

const RANGES: { label: string; months: number | null }[] = [
  { label: "1M", months: 1 },
  { label: "3M", months: 3 },
  { label: "6M", months: 6 },
  { label: "1Y", months: 12 },
  { label: "All", months: null },
];

function RangePicker({ value, onChange }: { value: string; onChange: (label: string) => void }) {
  return (
    <div role="group" aria-label="Chart range" className="inline-flex gap-0.5 rounded-lg bg-muted p-0.5">
      {RANGES.map((r) => (
        <Button
          key={r.label}
          size="xs"
          variant={value === r.label ? "outline" : "ghost"}
          aria-pressed={value === r.label}
          onClick={() => onChange(r.label)}
          className="min-w-9"
        >
          {r.label}
        </Button>
      ))}
    </div>
  );
}

/**
 * Closing prices with a range picker. Prices are converted to numbers only to
 * place points on screen; every label shows the API's exact value. Point at
 * the chart, or focus it and use the arrow keys, to read a day's close.
 */
export function PriceChart({
  prices,
  defaultRange = "1Y",
  className,
}: {
  prices: Price[];
  defaultRange?: string;
  className?: string;
}) {
  const [range, setRange] = useState(defaultRange);
  const [active, setActive] = useState<number | null>(null);
  const gradient = useId();
  const months = RANGES.find((r) => r.label === range)?.months ?? null;
  const points = chartPrices(prices, months);
  const first = points[0];
  const last = points.at(-1);
  const extremes = priceRange(points);

  if (!first || !last || !extremes || points.length < 2) {
    return <p className="text-sm text-muted-foreground">Not enough stored prices to draw a chart.</p>;
  }

  const { low, high } = extremes;
  const min = Number(low.price);
  const span = Number(high.price) - min || 1;
  const x = (i: number) => (i / (points.length - 1)) * WIDTH;
  const y = (v: number) => PAD_Y + (1 - (v - min) / span) * (HEIGHT - 2 * PAD_Y);
  const coords = points.map((p, i) => `${x(i).toFixed(1)},${y(Number(p.price)).toFixed(1)}`);
  const finalCount = last.is_final ? coords.length : coords.length - 1;
  const area = `0,${HEIGHT} ${coords.slice(0, finalCount).join(" ")} ${x(finalCount - 1).toFixed(1)},${HEIGHT}`;

  const index = active !== null && active < points.length ? active : points.length - 1;
  const shown = points[index] ?? last;
  const left = `${(index / (points.length - 1)) * 100}%`;
  const top = `${(y(Number(shown.price)) / HEIGHT) * 100}%`;

  const summary =
    `Closing prices from ${formatDate(first.trade_date)} to ${formatDate(last.trade_date)}: ` +
    `low ${formatDecimal(low.price)} on ${formatDate(low.trade_date)}, ` +
    `high ${formatDecimal(high.price)} on ${formatDate(high.trade_date)}.`;

  function point(event: PointerEvent<HTMLDivElement>) {
    const box = event.currentTarget.getBoundingClientRect();
    const fraction = Math.min(Math.max((event.clientX - box.left) / box.width, 0), 1);
    setActive(Math.round(fraction * (points.length - 1)));
  }

  function step(event: KeyboardEvent<HTMLDivElement>) {
    const moves: Record<string, number> = {
      ArrowLeft: index - 1,
      ArrowRight: index + 1,
      Home: 0,
      End: points.length - 1,
    };
    const next = moves[event.key];
    if (next === undefined) return;
    event.preventDefault();
    setActive(Math.min(Math.max(next, 0), points.length - 1));
  }

  return (
    <figure className={cn("flex flex-col gap-3", className)}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <output aria-live="polite" className="flex flex-wrap items-baseline gap-x-3 gap-y-0.5 text-sm">
          <span className="text-muted-foreground">{formatDate(shown.trade_date)}</span>
          <span className="font-semibold">
            {shown.currency} {formatDecimal(shown.price, 2, 2)}
          </span>
          {shown.volume !== null ? (
            <span className="text-xs text-muted-foreground">Vol {formatDecimal(String(shown.volume), 0)}</span>
          ) : null}
          {shown.is_final ? null : <span className="text-xs text-warning">intraday, not final</span>}
        </output>
        <RangePicker
          value={range}
          onChange={(label) => {
            setRange(label);
            setActive(null);
          }}
        />
      </div>
      <div
        tabIndex={0}
        role="group"
        aria-label="Price chart. Use the left and right arrow keys to read each day's close."
        onPointerMove={point}
        onPointerDown={point}
        onPointerLeave={() => setActive(null)}
        onKeyDown={step}
        onBlur={() => setActive(null)}
        className="relative h-56 touch-pan-y rounded-md outline-none focus-visible:ring-3 focus-visible:ring-ring/40"
      >
        <svg
          viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
          preserveAspectRatio="none"
          className="absolute inset-0 size-full overflow-visible text-chart-1"
          role="img"
          aria-label={summary}
        >
          <defs>
            <linearGradient id={gradient} x1="0" x2="0" y1="0" y2="1">
              <stop offset="0%" stopColor="currentColor" stopOpacity={0.12} />
              <stop offset="100%" stopColor="currentColor" stopOpacity={0} />
            </linearGradient>
          </defs>
          {[high, low].map((p) => (
            <line
              key={p.trade_date}
              x1={0}
              x2={WIDTH}
              y1={y(Number(p.price))}
              y2={y(Number(p.price))}
              stroke="var(--border)"
              strokeDasharray="3 4"
              vectorEffect="non-scaling-stroke"
            />
          ))}
          <polygon points={area} fill={`url(#${gradient})`} />
          <polyline
            points={coords.slice(0, finalCount).join(" ")}
            fill="none"
            stroke="currentColor"
            strokeWidth={1.75}
            strokeLinejoin="round"
            vectorEffect="non-scaling-stroke"
          />
          {last.is_final ? null : (
            // The current day may be intraday: drawn dashed.
            <polyline
              points={coords.slice(-2).join(" ")}
              fill="none"
              stroke="currentColor"
              strokeWidth={1.75}
              strokeDasharray="4 3"
              vectorEffect="non-scaling-stroke"
              opacity={0.6}
            />
          )}
        </svg>
        <span aria-hidden className="pointer-events-none absolute right-0 -translate-y-full pb-0.5 text-[0.6875rem] text-muted-foreground tabular-nums" style={{ top: `${(y(Number(high.price)) / HEIGHT) * 100}%` }}>
          High {formatDecimal(high.price, 2, 2)}
        </span>
        <span aria-hidden className="pointer-events-none absolute right-0 pt-0.5 text-[0.6875rem] text-muted-foreground tabular-nums" style={{ top: `${(y(Number(low.price)) / HEIGHT) * 100}%` }}>
          Low {formatDecimal(low.price, 2, 2)}
        </span>
        <span aria-hidden className="pointer-events-none absolute inset-y-0 w-px bg-foreground/25" style={{ left }} />
        <span
          aria-hidden
          className="pointer-events-none absolute size-2.5 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-background bg-foreground shadow"
          style={{ left, top }}
        />
      </div>
      <figcaption className="flex flex-wrap justify-between gap-2 text-xs text-muted-foreground">
        <span>{formatDate(first.trade_date)}</span>
        <span>
          Low {formatDecimal(low.price)} on {formatDate(low.trade_date)} · High {formatDecimal(high.price)} on{" "}
          {formatDate(high.trade_date)}
        </span>
        <span>{formatDate(last.trade_date)}</span>
      </figcaption>
    </figure>
  );
}
