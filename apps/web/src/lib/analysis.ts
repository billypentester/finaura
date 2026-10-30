import type { MetricValue, PeriodType, Price, StatementScope } from "@finura/shared-types";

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

/** The scope with more verified facts; consolidated when equal. */
export function preferredScope(factCounts: Record<StatementScope, number>): StatementScope {
  return factCounts.unconsolidated > factCounts.consolidated ? "unconsolidated" : "consolidated";
}
