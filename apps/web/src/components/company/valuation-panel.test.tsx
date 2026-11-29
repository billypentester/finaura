import type { ValuationRun, ValuationStatus, ValuationValue } from "@finura/shared-types";
import { cleanup, fireEvent, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { routeFetch } from "@/test/fetch-router";
import { renderWithQueryClient } from "@/test/render";

import { ValuationPanel } from "./valuation-panel";

function result(overrides: Partial<ValuationValue>): ValuationValue {
  return {
    key: "price_to_book",
    name: "Price to book",
    unit: "times",
    formula: "price / (total_equity / (share_capital / face value))",
    status: "computed",
    period_type: "instant",
    period_start: null,
    period_end: "2026-03-31",
    value: "2.9700000000",
    reason_code: null,
    reason: null,
    provisional: false,
    inputs: [],
    dividends: [],
    ...overrides,
  };
}

const RUN: ValuationRun = {
  id: "val-1",
  company_id: "ffc",
  statement_scope: "consolidated",
  valuation_version: "val-0.1.0",
  input_fingerprint: "abc",
  price_date: "2026-11-13",
  price: "569.12",
  currency: "PKR",
  price_source: "sarmaaya_price_history",
  computed_count: 2,
  blocked_count: 1,
  provisional_count: 1,
  created_by: "api:test",
  created_at: "2026-11-15T10:00:00Z",
  results: [
    result({}),
    result({
      key: "dividend_yield_trailing",
      name: "Dividend yield (trailing twelve months)",
      unit: "ratio",
      formula: "dividends per share with an ex-date in the last 12 months / price",
      period_type: null,
      period_end: null,
      value: "0.0879000000",
      provisional: true,
      dividends: [
        { event_id: "d1", ex_date: "2026-11-06", dividend_per_share: "18.5", source: "owner_market_database" },
      ],
    }),
    result({
      key: "ev_to_ebitda",
      name: "EV / EBITDA (last fiscal year)",
      status: "blocked",
      value: null,
      period_end: null,
      period_type: null,
      reason_code: "missing_input",
      reason: "no fiscal year with profit_before_tax, finance_costs, depreciation, amortisation before the price date",
    }),
  ],
};

const NO_MODEL_RUN = () => ({ latest_run: null, latest_is_current: false });

describe("ValuationPanel", () => {
  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  it("shows the multiples at the run's price, marking provisional ones", async () => {
    const latest: ValuationStatus = { latest_run: RUN, latest_is_current: true };
    routeFetch({
      "GET /companies/FFC/valuation-runs/latest": () => latest,
      "GET /companies/FFC/valuation-model-runs/latest": NO_MODEL_RUN,
    });
    renderWithQueryClient(<ValuationPanel symbol="FFC" scope="consolidated" />);

    expect(await screen.findByText(/At PKR 569\.12, the final price on/)).toBeDefined();
    const [, pb, dividendYield, ev] = screen.getAllByRole("row");
    expect(within(pb!).queryByText("†")).toBeNull();
    expect(within(dividendYield!).getByText("†")).toBeDefined();
    expect(within(dividendYield!).getByText("last 12 months")).toBeDefined();
    expect(within(ev!).getByText("blocked")).toBeDefined();

    fireEvent.click(within(dividendYield!).getByRole("button", { name: "Dividend yield (trailing twelve months)" }));
    const details = screen.getByRole("region", { name: "Valuation details" });
    expect(details.textContent).toContain("Provisional: a third-party figure stands in");
    expect(details.textContent).toContain("third-party");
  });

  it("values the company on request and says when no price is stored", async () => {
    routeFetch({
      "GET /companies/FFC/valuation-runs/latest": () => ({ latest_run: null, latest_is_current: false }),
      "GET /companies/FFC/valuation-model-runs/latest": NO_MODEL_RUN,
      "POST /companies/FFC/valuation-runs": () => [
        422,
        { error: { code: "validation_error", message: "no final share price is stored for FFC", request_id: null } },
      ],
    });
    renderWithQueryClient(<ValuationPanel symbol="FFC" scope="consolidated" />);
    expect(await screen.findByText(/No valuation has been run/)).toBeDefined();

    fireEvent.click(screen.getByRole("button", { name: "Value at the latest price" }));
    expect((await screen.findByRole("alert")).textContent).toContain("no final share price");
  });
});
