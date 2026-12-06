import type { CalculationStatus, MetricValue, PeriodType, Price, StatementScope } from "@finura/shared-types";

/** Prices come newest first. The latest final close, never an intraday row. */
export function latestFinalPrice(prices: Price[]): Price | undefined {
  return prices.find((p) => p.is_final);
}

/** Today's row while the session may still be trading. */
export function provisionalPrice(prices: Price[]): Price | undefined {
  const newest = prices[0];
  return newest && !newest.is_final ? newest : undefined;
}

const PERIOD_PREFERENCE: Record<PeriodType, number> = {
  quarter: 0,
  instant: 1,
  year_to_date: 2,
  annual: 3,
};

/**
 * One value per metric: the computed value for the most recent period
 * (a quarter before a cumulative period ending on the same date). Metric
 * order follows the calculation run.
 */
export function headlineMetrics(values: MetricValue[]): MetricValue[] {
  const best = new Map<string, MetricValue>();
  for (const value of values) {
    if (value.status !== "computed" || !value.period_end) continue;
    const current = best.get(value.metric_key);
    if (
      !current?.period_end ||
      value.period_end > current.period_end ||
      (value.period_end === current.period_end &&
        PERIOD_PREFERENCE[value.period_type ?? "annual"] <
          PERIOD_PREFERENCE[current.period_type ?? "annual"])
    ) {
      best.set(value.metric_key, value);
    }
  }
  return [...best.values()];
}

type ScopeCoverage = Pick<CalculationStatus, "fact_count" | "latest_period_end">;

/**
 * The scope whose verified facts reach the latest period, then the one with
 * more of them; consolidated when equal (the API's company brief chooses alike).
 */
export function preferredScope(coverage: Partial<Record<StatementScope, ScopeCoverage>>): StatementScope {
  const rank = (scope: StatementScope) => {
    const found = coverage[scope];
    return { end: found?.latest_period_end ?? "", count: found?.fact_count ?? 0 };
  };
  const consolidated = rank("consolidated");
  const unconsolidated = rank("unconsolidated");
  const later =
    unconsolidated.end > consolidated.end ||
    (unconsolidated.end === consolidated.end && unconsolidated.count > consolidated.count);
  return later ? "unconsolidated" : "consolidated";
}

/** The ISO date `months` calendar months before `iso`, without time-zone conversion. */
export function monthsBefore(iso: string, months: number): string {
  const date = new Date(`${iso.slice(0, 10)}T00:00:00Z`);
  date.setUTCMonth(date.getUTCMonth() - months);
  return date.toISOString().slice(0, 10);
}

/**
 * Prices oldest first, limited to the last `months` before the newest one
 * (all of them when `months` is null).
 */
export function chartPrices(prices: Price[], months: number | null): Price[] {
  const sorted = [...prices].sort((a, b) => a.trade_date.localeCompare(b.trade_date));
  const last = sorted.at(-1);
  if (!last || months === null) return sorted;
  const from = monthsBefore(last.trade_date, months);
  return sorted.filter((p) => p.trade_date >= from);
}

/**
 * The lowest and highest close among `prices`. Prices are compared as numbers
 * only to choose the rows; the rows keep the API's exact values.
 */
export function priceRange(prices: Price[]): { low: Price; high: Price } | undefined {
  const [first] = prices;
  if (!first) return undefined;
  let low = first;
  let high = first;
  for (const p of prices) {
    if (Number(p.price) < Number(low.price)) low = p;
    if (Number(p.price) > Number(high.price)) high = p;
  }
  return { low, high };
}

export type RatioGroup = "profitability" | "liquidity" | "leverage" | "growth" | "cash_flow";

export const RATIO_GROUPS: { key: RatioGroup; label: string }[] = [
  { key: "profitability", label: "Profitability" },
  { key: "liquidity", label: "Liquidity" },
  { key: "leverage", label: "Leverage" },
  { key: "growth", label: "Growth" },
  { key: "cash_flow", label: "Cash flow" },
];

const LIQUIDITY_METRICS = new Set(["current_ratio"]);

/**
 * How a metric is grouped for reading. The API's "balance_sheet" category is
 * split into liquidity (the current ratio) and leverage (borrowings, debt and
 * equity ratios); the other categories map one to one. Null for a category
 * this version does not know.
 */
export function ratioGroup(metric: Pick<MetricValue, "category" | "metric_key">): RatioGroup | null {
  switch (metric.category) {
    case "profitability":
    case "growth":
    case "cash_flow":
      return metric.category;
    case "balance_sheet":
      return LIQUIDITY_METRICS.has(metric.metric_key) ? "liquidity" : "leverage";
    default:
      return null;
  }
}

/** The period ends with a computed value, newest first. */
export function computedPeriodEnds(values: MetricValue[]): string[] {
  const ends = new Set(values.flatMap((v) => (v.status === "computed" && v.period_end ? [v.period_end] : [])));
  return [...ends].sort((a, b) => b.localeCompare(a));
}

/**
 * Every metric in the run (in run order) with its value: the latest computed
 * one (as `headlineMetrics`), or the one for `periodEnd` when given; null
 * where the metric has no computed value for it.
 */
export function metricsAt(
  values: MetricValue[],
  periodEnd: string | null,
): { metric: Pick<MetricValue, "metric_key" | "name" | "category">; value: MetricValue | null }[] {
  const chosen = headlineMetrics(periodEnd === null ? values : values.filter((v) => v.period_end === periodEnd));
  const byKey = new Map(chosen.map((v) => [v.metric_key, v]));
  const seen = new Set<string>();
  return values.flatMap((v) => {
    if (seen.has(v.metric_key)) return [];
    seen.add(v.metric_key);
    return [{ metric: v, value: byKey.get(v.metric_key) ?? null }];
  });
}

/** Whole calendar days from one ISO date to another, without time-zone conversion. */
export function daysBetween(from: string, to: string): number {
  const day = (iso: string) => Date.parse(`${iso.slice(0, 10)}T00:00:00Z`) / 86_400_000;
  return Math.round(day(to) - day(from));
}

/**
 * Days without a stored close before prices count as stale: more than a
 * weekend plus the longest usual PSX holiday run (Eid), so ordinary closures
 * do not raise it.
 */
export const STALE_PRICE_DAYS = 7;

/** How old the latest final close is, and whether that is stale, as of `today` (ISO date). */
export function priceAge(prices: Price[], today: string): { days: number; stale: boolean } | undefined {
  const close = latestFinalPrice(prices);
  if (!close) return undefined;
  const days = daysBetween(close.trade_date, today);
  return { days, stale: days > STALE_PRICE_DAYS };
}
