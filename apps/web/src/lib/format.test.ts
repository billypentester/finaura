import { describe, expect, it } from "vitest";

import { formatDate, formatMetric, formatMoney, formatPeriod, humanize, shiftDecimal } from "./format";

describe("shiftDecimal", () => {
  it.each([
    ["613298162000", -6, "613298.162"],
    ["0.3750000000", 2, "37.5"],
    ["561.05", 0, "561.05"],
    ["-1500", -3, "-1.5"],
    ["5", -3, "0.005"],
    ["0.001", 3, "1"],
    ["-0.000", 2, "0"],
    ["12", 2, "1200"],
    // Python Decimal strings with an exponent
    ["0E-10", 2, "0"],
    ["1E+1", 0, "10"],
    ["2.5E-3", 2, "0.25"],
  ])("shifts %s by %i to %s", (value, power, expected) => {
    expect(shiftDecimal(value, power)).toBe(expected);
  });

  it("rejects non-decimals", () => {
    expect(() => shiftDecimal("1.2.3", 1)).toThrow("not a decimal");
    expect(() => shiftDecimal("NaN", 1)).toThrow("not a decimal");
  });
});

describe("formatting", () => {
  it("formats money exactly in millions", () => {
    expect(formatMoney("613298162000", "PKR")).toBe("PKR 613,298.2m");
    // Exact: a float would turn 0.05 rounding into 0.04999…
    expect(formatMoney("1250000", "PKR", "millions", 0)).toBe("PKR 1m");
    expect(formatMoney("561.05", "PKR", "units", 2)).toBe("PKR 561.05");
  });

  it("formats metrics by unit", () => {
    expect(formatMetric("0.3750000000", "ratio", null)).toBe("37.50%");
    expect(formatMetric("-0.0123456789", "ratio", null)).toBe("-1.23%");
    expect(formatMetric("1.8349000000", "times", null)).toBe("1.83×");
    expect(formatMetric("0E-10", "ratio", null)).toBe("0.00%");
    expect(formatMetric("-25000000", "monetary", "PKR")).toBe("PKR -25.0m");
  });

  it("formats dates without time-zone shifts", () => {
    expect(formatDate("2026-09-30")).toBe("30 Sep 2026");
    expect(formatPeriod("quarter", "2026-09-30")).toBe("Quarter to 30 Sep 2026");
    expect(formatPeriod(null, null)).toBe("—");
  });

  it("humanizes keys", () => {
    expect(humanize("profit_or_loss")).toBe("Profit or loss");
  });
});
