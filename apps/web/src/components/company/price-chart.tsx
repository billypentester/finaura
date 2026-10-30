import type { Price } from "@finura/shared-types";
import { cn } from "cn";

import { formatDate, formatDecimal } from "@/lib/format";

const WIDTH = 600;
const HEIGHT = 160;
const PAD = 4;

/**
 * A closing-price line. Prices are converted to numbers only to place points
 * on screen; every label shows the API's exact value.
 */
export function PriceChart({ prices, className }: { prices: Price[]; className?: string }) {
  const points = [...prices].sort((a, b) => a.trade_date.localeCompare(b.trade_date));
  const first = points[0];
  const last = points.at(-1);
  if (!first || !last || points.length < 2) {
    return <p className="text-sm text-muted-foreground">Not enough stored prices to draw a chart.</p>;
  }

  const values = points.map((p) => Number(p.price));
  const low = points[values.indexOf(Math.min(...values))] ?? first;
  const high = points[values.indexOf(Math.max(...values))] ?? first;
  const min = Number(low.price);
  const range = Number(high.price) - min || 1;
  const x = (i: number) => PAD + (i / (points.length - 1)) * (WIDTH - 2 * PAD);
  const y = (v: number) => PAD + (1 - (v - min) / range) * (HEIGHT - 2 * PAD);
  const coords = values.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`);
  const finalCount = last.is_final ? coords.length : coords.length - 1;

  const summary =
    `Closing prices from ${formatDate(first.trade_date)} to ${formatDate(last.trade_date)}: ` +
    `low ${formatDecimal(low.price)} on ${formatDate(low.trade_date)}, ` +
    `high ${formatDecimal(high.price)} on ${formatDate(high.trade_date)}.`;

  return (
    <figure className={cn("flex flex-col gap-1", className)}>
      <svg
        viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
        preserveAspectRatio="none"
        className="h-40 w-full text-foreground"
        role="img"
        aria-label={summary}
      >
        <polyline
          points={coords.slice(0, finalCount).join(" ")}
          fill="none"
          stroke="currentColor"
          strokeWidth={1.5}
          vectorEffect="non-scaling-stroke"
        />
        {last.is_final ? null : (
          // The current day may be intraday: drawn dashed.
          <polyline
            points={coords.slice(-2).join(" ")}
            fill="none"
            stroke="currentColor"
            strokeWidth={1.5}
            strokeDasharray="4 3"
            vectorEffect="non-scaling-stroke"
            opacity={0.6}
          />
        )}
      </svg>
      <figcaption className="flex flex-wrap justify-between gap-2 text-xs text-muted-foreground">
        <span>{formatDate(first.trade_date)}</span>
        <span>
          Low {formatDecimal(low.price)} · High {formatDecimal(high.price)}
        </span>
        <span>{formatDate(last.trade_date)}</span>
      </figcaption>
    </figure>
  );
}
