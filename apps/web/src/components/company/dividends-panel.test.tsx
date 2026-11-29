import type { Dividend, DividendAnalysis, DividendList, DividendRefresh } from "@finura/shared-types";
import { cleanup, fireEvent, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { routeFetch } from "@/test/fetch-router";
import { renderWithQueryClient } from "@/test/render";

import { DividendsPanel } from "./dividends-panel";

function dividend(reference: string, overrides: Partial<Dividend>): Dividend {
  return {
    ex_date: "2026-08-10",
    year: 2026,
    dividend_per_share: "14.5",
    face_value: "10",
    payout_percent: "145",
    currency: "PKR",
    issues: [],
    source_reference: reference,
    retrieved_at: "2026-11-15T10:00:00Z",
    ...overrides,
  };
}

const LIST: DividendList = {
  symbol: "SYNTH",
  source: "owner_market_database",
  attribution: "Dividend data: Sarmaaya, via the owner's market database",
  third_party: true,
  items: [
    dividend("d3", {}),
    dividend("d2", { ex_date: "2020-12-07", year: 2020, dividend_per_share: "2.55", issues: ["possible_duplicate"] }),
    dividend("d1", { ex_date: null, year: 2019, dividend_per_share: "10.8", issues: ["year_only_date"] }),
  ],
};

/** An analysis with no fiscal years, so the only table is the dated history. */
const NO_YEARS: DividendAnalysis = {
  symbol: "SYNTH",
  statement_scope: "consolidated",
  analysis_version: "div-0.1.0",
  face_value: "10",
  currency: "PKR",
  price: null,
  price_date: null,
  dividend_source: "owner_market_database",
  distribution_source: "scstrade",
  provisional: true,
  years: [],
  summary: {
    latest_fiscal_year: null,
    dividend_yield: null,
    dividend_yield_reason: "the source covers no fiscal year",
    years_covered: 0,
    years_matched: 0,
    years_paid: 0,
    consecutive_years: 0,
    cuts: 0,
    growth_rate: null,
    growth_from: null,
    growth_to: null,
    growth_reason: "needs two matched fiscal years",
  },
};

describe("DividendsPanel", () => {
  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  it("labels the history as third-party and shows each row's issues", async () => {
    routeFetch({
      "GET /companies/SYNTH/dividends": () => LIST,
      "GET /companies/SYNTH/dividends/analysis": () => NO_YEARS,
    });
    renderWithQueryClient(<DividendsPanel symbol="SYNTH" scope="consolidated" />);

    expect(await screen.findByText(/Third-party data \(Dividend data: Sarmaaya/)).toBeDefined();
    expect(await screen.findByText(/lists no fiscal-year dividends for SYNTH yet/)).toBeDefined();
    const rows = screen.getAllByRole("row").slice(1);
    expect(rows).toHaveLength(3);
    expect(within(rows[0]!).queryByText("possible duplicate")).toBeNull();
    expect(within(rows[1]!).getByText("possible duplicate")).toBeDefined();
    expect(within(rows[2]!).getByText("2019 (year only)")).toBeDefined();
    expect(within(rows[2]!).getByText("no ex-date")).toBeDefined();
    // Each issue shown is explained once below the table.
    expect(screen.getByText(/its placeholder for a year whose ex-dates it lacks/)).toBeDefined();
  });

  it("refreshes from the source and reports revisions it did not apply", async () => {
    const result: DividendRefresh = {
      symbol: "SYNTH",
      retrieved_at: "2026-11-15T10:00:00Z",
      received: 4,
      inserted: 1,
      unchanged: 2,
      revisions: [{ reference: "d3", ex_date: "2026-08-10", stored: "14.5", reported: "15" }],
      no_longer_listed: 0,
    };
    routeFetch({
      "GET /companies/SYNTH/dividends": () => LIST,
      "GET /companies/SYNTH/dividends/analysis": () => NO_YEARS,
      "POST /companies/SYNTH/dividends/refresh": () => result,
    });
    renderWithQueryClient(<DividendsPanel symbol="SYNTH" scope="consolidated" />);
    fireEvent.click(screen.getByRole("button", { name: "Refresh dividends" }));

    expect(await screen.findByText("4 received, 1 new, 1 revisions reported (stored values kept)")).toBeDefined();
  });
});
