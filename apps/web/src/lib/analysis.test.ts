import type { MetricValue, Price } from "@finura/shared-types";
import { describe, expect, it } from "vitest";

import { headlineMetrics, latestFinalPrice, preferredScope, provisionalPrice } from "./analysis";

function price(trade_date: string, is_final: boolean): Price {
  return {
    trade_date,
    is_final,
    price: "561.05",
    currency: "PKR",
    volume: 1,
    market_cap: null,
    retrieved_at: "2026-10-30T08:00:00Z",
    source_url: "https://prices.example",
  };
}

function metric(overrides: Partial<MetricValue>): MetricValue {
  return {
    metric_key: "gross_margin",
    name: "Gross margin",
    category: "profitability",
    unit: "ratio",
    formula: "gross_profit / revenue",
    status: "computed",
    period_type: "quarter",
    period_start: null,
    period_end: "2026-09-30",
    value: "0.3",
    currency: null,
    reason_code: null,
    reason: null,
    provisional: false,
    inputs: [],
    ...overrides,
  };
}

describe("prices", () => {
  it("never treats an intraday row as the latest close", () => {
    const prices = [price("2026-10-30", false), price("2026-10-29", true)];
    expect(latestFinalPrice(prices)?.trade_date).toBe("2026-10-29");
    expect(provisionalPrice(prices)?.trade_date).toBe("2026-10-30");
    expect(provisionalPrice(prices.slice(1))).toBeUndefined();
  });
});

describe("headlineMetrics", () => {
  it("keeps the latest computed value per metric", () => {
    const values = [
      metric({ period_end: "2026-06-30", value: "0.2" }),
      metric({ period_end: "2026-09-30", period_type: "year_to_date", value: "0.25" }),
      metric({ period_end: "2026-09-30", value: "0.3" }),
      metric({ period_end: "2026-12-31", status: "blocked", value: null }),
      metric({ metric_key: "current_ratio", unit: "times", period_type: "instant", value: "1.5" }),
    ];
    expect(headlineMetrics(values).map((m) => [m.metric_key, m.value])).toEqual([
      ["gross_margin", "0.3"],
      ["current_ratio", "1.5"],
    ]);
  });
});

describe("preferredScope", () => {
  const coverage = (fact_count: number, latest_period_end: string | null = "2026-09-30") => ({
    fact_count,
    latest_period_end,
  });

  it("chooses the scope whose verified facts reach the latest period", () => {
    // FFC on 2026-12-05: more standalone facts, but they stop at Dec 2025.
    expect(
      preferredScope({ consolidated: coverage(998), unconsolidated: coverage(1243, "2025-12-31") }),
    ).toBe("consolidated");
    expect(
      preferredScope({ consolidated: coverage(40, "2026-06-30"), unconsolidated: coverage(3) }),
    ).toBe("unconsolidated");
  });

  it("then chooses the scope with more verified facts, consolidated when equal", () => {
    expect(preferredScope({ consolidated: coverage(40), unconsolidated: coverage(0, null) })).toBe("consolidated");
    expect(preferredScope({ consolidated: coverage(140), unconsolidated: coverage(679) })).toBe("unconsolidated");
    expect(preferredScope({ consolidated: coverage(5), unconsolidated: coverage(5) })).toBe("consolidated");
    expect(preferredScope({})).toBe("consolidated");
  });
});
