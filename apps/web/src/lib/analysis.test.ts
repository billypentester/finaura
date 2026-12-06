import type { MetricValue, Price } from "@finura/shared-types";
import { describe, expect, it } from "vitest";

import {
  chartPrices,
  computedPeriodEnds,
  daysBetween,
  headlineMetrics,
  latestFinalPrice,
  metricsAt,
  monthsBefore,
  preferredScope,
  priceAge,
  priceRange,
  provisionalPrice,
  ratioGroup,
} from "./analysis";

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

describe("monthsBefore", () => {
  it("steps back calendar months without time-zone drift", () => {
    expect(monthsBefore("2026-12-04", 1)).toBe("2026-11-04");
    expect(monthsBefore("2026-03-15", 12)).toBe("2025-03-15");
  });

  it("rolls a missing day over as the calendar does", () => {
    // 31 Mar minus a month is "31 Feb", which is 3 Mar.
    expect(monthsBefore("2026-03-31", 1)).toBe("2026-03-03");
  });
});

describe("chartPrices", () => {
  const prices = [price("2026-12-04", true), price("2026-06-01", true), price("2026-11-20", true)];

  it("sorts oldest first and keeps everything without a range", () => {
    expect(chartPrices(prices, null).map((p) => p.trade_date)).toEqual(["2026-06-01", "2026-11-20", "2026-12-04"]);
  });

  it("keeps the months before the newest price", () => {
    expect(chartPrices(prices, 1).map((p) => p.trade_date)).toEqual(["2026-11-20", "2026-12-04"]);
  });

  it("returns nothing for no prices", () => {
    expect(chartPrices([], 3)).toEqual([]);
  });
});

describe("priceRange", () => {
  it("picks the rows with the lowest and highest close, keeping their exact values", () => {
    const low = { ...price("2026-01-02", true), price: "99.10" };
    const high = { ...price("2026-01-03", true), price: "120.50" };
    const middle = { ...price("2026-01-01", true), price: "105" };
    expect(priceRange([middle, low, high])).toEqual({ low, high });
  });

  it("is undefined without prices", () => {
    expect(priceRange([])).toBeUndefined();
  });
});

describe("ratioGroup", () => {
  it("splits balance-sheet metrics into liquidity and leverage", () => {
    expect(ratioGroup({ category: "balance_sheet", metric_key: "current_ratio" })).toBe("liquidity");
    expect(ratioGroup({ category: "balance_sheet", metric_key: "debt_to_equity" })).toBe("leverage");
  });

  it("keeps the other categories and rejects unknown ones", () => {
    expect(ratioGroup({ category: "cash_flow", metric_key: "free_cash_flow" })).toBe("cash_flow");
    expect(ratioGroup({ category: "valuation", metric_key: "price_to_earnings" })).toBeNull();
  });
});

describe("metricsAt", () => {
  const values = [
    metric({ period_end: "2026-09-30", value: "0.3" }),
    metric({ period_end: "2026-06-30", value: "0.2" }),
    metric({ metric_key: "net_margin", name: "Net margin", period_end: "2026-06-30", value: "0.1" }),
    metric({ metric_key: "current_ratio", name: "Current ratio", status: "blocked", value: null }),
  ];

  it("lists every metric once with its latest computed value", () => {
    const rows = metricsAt(values, null);
    expect(rows.map((r) => [r.metric.metric_key, r.value?.value ?? null])).toEqual([
      ["gross_margin", "0.3"],
      ["net_margin", "0.1"],
      ["current_ratio", null],
    ]);
  });

  it("chooses the values for one period end, leaving the rest empty", () => {
    const rows = metricsAt(values, "2026-09-30");
    expect(rows.map((r) => r.value?.value ?? null)).toEqual(["0.3", null, null]);
  });

  it("lists computed period ends newest first", () => {
    expect(computedPeriodEnds(values)).toEqual(["2026-09-30", "2026-06-30"]);
  });
});

describe("priceAge", () => {
  it("counts calendar days across month and year ends", () => {
    expect(daysBetween("2026-12-31", "2027-01-02")).toBe(2);
    expect(daysBetween("2026-12-04", "2026-12-04")).toBe(0);
  });

  it("ages the latest final close, not an intraday row", () => {
    const prices = [price("2026-12-06", false), price("2026-12-04", true)];
    expect(priceAge(prices, "2026-12-06")).toEqual({ days: 2, stale: false });
  });

  it("is stale only after more than a week without a close", () => {
    expect(priceAge([price("2026-11-29", true)], "2026-12-06")).toEqual({ days: 7, stale: false });
    expect(priceAge([price("2026-11-28", true)], "2026-12-06")).toEqual({ days: 8, stale: true });
  });

  it("is undefined without a final close", () => {
    expect(priceAge([price("2026-12-06", false)], "2026-12-06")).toBeUndefined();
  });
});
