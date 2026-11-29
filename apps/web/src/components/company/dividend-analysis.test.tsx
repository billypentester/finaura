import type { DividendAnalysis as Analysis, DividendYear } from "@finura/shared-types";
import { cleanup, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { routeFetch } from "@/test/fetch-router";
import { renderWithQueryClient } from "@/test/render";

import { DividendAnalysis } from "./dividend-analysis";

function year(fiscalYear: string, overrides: Partial<DividendYear>): DividendYear {
  return {
    fiscal_year: fiscalYear,
    period_start: "2023-07-01",
    period_end: "2024-06-30",
    attribution: "matched",
    dividends: [
      { event_id: "e1", ex_date: "2024-02-02", dividend_per_share: "98" },
      { event_id: "e2", ex_date: "2024-09-16", dividend_per_share: "134" },
    ],
    dividend_per_share: "232",
    source_total_per_share: "232",
    bonus_percent: "800",
    right_percent: "0",
    adjustment_factor: "9",
    dividend_per_share_adjusted: "25.7777777778",
    eps: { concept: "eps_basic", value: "64.37", third_party_sources: ["scstrade"] },
    eps_adjusted: "64.37",
    payout_ratio: "0.4004626034",
    dividend_cover: "2.4971120690",
    notes: [],
    distribution_observation_ids: [],
    ...overrides,
  };
}

const ANALYSIS: Analysis = {
  symbol: "SYNTH",
  statement_scope: "unconsolidated",
  analysis_version: "div-0.1.0",
  face_value: "10",
  currency: "PKR",
  price: "719.3",
  price_date: "2026-11-13",
  dividend_source: "owner_market_database",
  distribution_source: "scstrade",
  provisional: true,
  years: [
    year("FY2024", {}),
    year("FY2025", {
      attribution: "unmatched",
      dividends: [],
      dividend_per_share: null,
      bonus_percent: "0",
      adjustment_factor: "1",
      dividend_per_share_adjusted: null,
      eps: null,
      eps_adjusted: null,
      payout_ratio: null,
      dividend_cover: null,
      notes: ["no run of dividends adds up to the source's 17.00 for FY2025"],
    }),
    year("FY2026", {
      attribution: "unconfirmed",
      dividends: [{ event_id: "e3", ex_date: "2026-01-30", dividend_per_share: "8.3" }],
      dividend_per_share: "8.3",
      source_total_per_share: null,
      bonus_percent: null,
      adjustment_factor: "1",
      dividend_per_share_adjusted: "8.3",
      eps: null,
      eps_adjusted: null,
      payout_ratio: null,
      dividend_cover: null,
    }),
  ],
  summary: {
    latest_fiscal_year: null,
    dividend_yield: null,
    dividend_yield_reason: "FY2025's dividends could not be matched to the source",
    years_covered: 2,
    years_matched: 1,
    years_paid: 1,
    consecutive_years: 0,
    cuts: 0,
    growth_rate: null,
    growth_from: null,
    growth_to: null,
    growth_reason: "needs two matched fiscal years",
  },
};

describe("DividendAnalysis", () => {
  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  it("shows each fiscal year restated for bonus issues, and why figures are missing", async () => {
    const calls = routeFetch({ "GET /companies/SYNTH/dividends/analysis": () => ANALYSIS });
    renderWithQueryClient(<DividendAnalysis symbol="SYNTH" scope="unconsolidated" />);

    expect(await screen.findByText(/No yield: FY2025's dividends could not be matched/)).toBeDefined();
    expect(calls[0]!.url.searchParams.get("scope")).toBe("unconsolidated");
    const [, fy2024, fy2025, fy2026] = screen.getAllByRole("row");
    expect(within(fy2024!).getByText("800%")).toBeDefined();
    expect(within(fy2024!).getByText("PKR 25.7778")).toBeDefined();
    expect(within(fy2024!).getByText("40.05%")).toBeDefined();
    expect(within(fy2024!).getByText("2.50×")).toBeDefined();
    expect(within(fy2024!).getByText("†")).toBeDefined(); // third-party EPS
    expect(within(fy2025!).getByText("not matched")).toBeDefined();
    expect(within(fy2026!).getByText("unconfirmed")).toBeDefined();
    expect(screen.getByText(/no run of dividends adds up to the source's 17\.00/)).toBeDefined();
    expect(screen.getByText(/Provisional, third-party/)).toBeDefined();
  });

  it("states the yield and growth when they can be worked out", async () => {
    routeFetch({
      "GET /companies/SYNTH/dividends/analysis": () => ({
        ...ANALYSIS,
        years: [year("FY2024", {})],
        summary: {
          ...ANALYSIS.summary,
          latest_fiscal_year: "FY2024",
          dividend_yield: "0.0358371337",
          dividend_yield_reason: null,
          years_matched: 2,
          years_paid: 2,
          consecutive_years: 2,
          growth_rate: "0.25",
          growth_from: "FY2023",
          growth_to: "FY2024",
          growth_reason: null,
        },
      }),
    });
    renderWithQueryClient(<DividendAnalysis symbol="SYNTH" scope="unconsolidated" />);

    expect(
      await screen.findByText(
        /FY2024's dividends are 3\.58% of the final price of PKR 719\.30 .* grew 25\.00% a year from FY2023 to FY2024/,
      ),
    ).toBeDefined();
  });
});
