import type { ValuationModelRun, ValuationModelValue } from "@finura/shared-types";
import { cleanup, fireEvent, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { routeFetch } from "@/test/fetch-router";
import { renderWithQueryClient } from "@/test/render";

import { ValuationModels } from "./valuation-models";

function value(overrides: Partial<ValuationModelValue>): ValuationModelValue {
  return {
    model: "dcf",
    scenario: "base",
    name: "Discounted cash flow (equity)",
    formula: "sum(FCF x (1 + g)^t / (1 + r)^t, ...)",
    status: "computed",
    period_type: "annual",
    period_start: "2025-01-01",
    period_end: "2025-12-31",
    value_per_share: "808.9772727273",
    difference_to_price: "0.6179545455",
    breakdown: {
      base: "60000000000",
      present_value_forecast: "111942148760.33",
      present_value_terminal: "697035123966.94",
      equity_value: "808977272727.27",
    },
    reason_code: null,
    reason: null,
    provisional: true,
    inputs: [],
    ...overrides,
  };
}

const BASE = { cost_of_equity: "0.18", growth_rate: "0.05", terminal_growth_rate: "0.04", payout_ratio: "0.7" };

const RUN: ValuationModelRun = {
  id: "run-1",
  company_id: "ffc",
  statement_scope: "consolidated",
  model_version: "model-0.1.0",
  input_fingerprint: "abc",
  price_date: "2026-11-13",
  price: "500",
  currency: "PKR",
  price_source: "sarmaaya_price_history",
  assumptions: { forecast_years: 5, scenarios: { base: BASE, bear: null, bull: null } },
  note: "policy rate plus a premium",
  computed_count: 1,
  blocked_count: 1,
  provisional_count: 1,
  created_by: "api:test",
  created_at: "2026-11-29T10:00:00Z",
  results: [
    value({}),
    value({
      model: "ddm",
      name: "Dividend discount",
      status: "blocked",
      value_per_share: null,
      difference_to_price: null,
      breakdown: null,
      reason_code: "negative_base",
      reason: "trailing-twelve-month EPS is -5",
      provisional: false,
    }),
  ],
  sensitivities: [
    {
      model: "dcf",
      cost_of_equity: ["0.16", "0.17", "0.18", "0.19", "0.20"],
      terminal_growth_rate: ["0.030", "0.035", "0.040", "0.045", "0.050"],
      values: [
        ["900", "910", "920", "930", "940"],
        ["850", "860", "870", "880", "890"],
        ["800", "805", "808.9772727273", "815", "820"],
        ["750", "760", "770", "780", "790"],
        ["700", "710", "720", "730", null],
      ],
    },
  ],
};

describe("ValuationModels", () => {
  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  it("prefills the form with the latest run's assumptions and shows its values", async () => {
    routeFetch({
      "GET /companies/FFC/valuation-model-runs/latest": () => ({ latest_run: RUN, latest_is_current: false }),
    });
    renderWithQueryClient(<ValuationModels symbol="FFC" scope="consolidated" />);

    const costOfEquity = await screen.findByLabelText("Base: Cost of equity (%)");
    expect((costOfEquity as HTMLInputElement).value).toBe("18");
    expect((screen.getByLabelText("Forecast years before the terminal value") as HTMLInputElement).value).toBe("5");
    expect(screen.queryByLabelText("Bear: Cost of equity (%)")).toBeNull();
    expect(screen.getByText(/out of date/)).toBeDefined();
    expect(screen.getByText("Your note: policy rate plus a premium")).toBeDefined();

    const results = screen.getAllByRole("table")[1]!;
    const [, dcf, ddm] = within(results).getAllByRole("row");
    expect(within(dcf!).getByText(/PKR 808\.98/)).toBeDefined();
    expect(within(dcf!).getByText("61.80% against the price")).toBeDefined();
    expect(within(dcf!).getByText("†")).toBeDefined();
    expect(within(ddm!).getByText("blocked").getAttribute("title")).toBe("trailing-twelve-month EPS is -5");

    const sensitivity = screen.getByRole("table", { name: "Discounted cash flow (equity) sensitivity" });
    expect(within(sensitivity).getByText("PKR 808.98").className).toContain("font-semibold");
    expect(within(sensitivity).getByText("—")).toBeDefined(); // not meaningful

    fireEvent.click(within(dcf!).getByRole("button", { name: "Discounted cash flow (equity)" }));
    const details = screen.getByRole("region", { name: "Model details" });
    // Free cash flow and present values are amounts for all shares, in millions.
    expect(details.textContent).toContain("PKR 60,000.0m");
    expect(details.textContent).toContain("PKR 697,035.1m");
  });

  it("sends rates as exact fraction strings, with optional scenarios", async () => {
    const calls = routeFetch({
      "GET /companies/FFC/valuation-model-runs/latest": () => ({ latest_run: null, latest_is_current: false }),
      "POST /companies/FFC/valuation-model-runs": () => RUN,
    });
    renderWithQueryClient(<ValuationModels symbol="FFC" scope="consolidated" />);
    expect(await screen.findByText("No model run in this scope yet.")).toBeDefined();
    expect((screen.getByLabelText("Base: Cost of equity (%)") as HTMLInputElement).value).toBe("");

    const fill = (label: string, text: string) => fireEvent.change(screen.getByLabelText(label), { target: { value: text } });
    fill("Base: Cost of equity (%)", "18.5");
    fill("Base: Growth in the forecast years (%)", "5");
    fill("Base: Terminal growth (%)", "4");
    fill("Base: Payout ratio (dividend discount) (%)", "70");
    fill("Forecast years before the terminal value", "5");
    fireEvent.click(screen.getByRole("checkbox", { name: "Bull" }));
    fill("Bull: Cost of equity (%)", "16");
    fill("Bull: Growth in the forecast years (%)", "8");
    fill("Bull: Terminal growth (%)", "5");
    fill("Bull: Payout ratio (dividend discount) (%)", "80");
    fireEvent.click(screen.getByRole("button", { name: "Run the models" }));

    await screen.findByLabelText("Base: Cost of equity (%)");
    await vi.waitFor(() => expect(calls.some((c) => c.method === "POST")).toBe(true));
    const post = calls.find((c) => c.method === "POST")!;
    expect(post.url.searchParams.get("scope")).toBe("consolidated");
    expect(JSON.parse(String(post.init?.body))).toEqual({
      forecast_years: 5,
      scenarios: {
        base: { cost_of_equity: "0.185", growth_rate: "0.05", terminal_growth_rate: "0.04", payout_ratio: "0.7" },
        bear: null,
        bull: { cost_of_equity: "0.16", growth_rate: "0.08", terminal_growth_rate: "0.05", payout_ratio: "0.8" },
      },
      note: null,
    });
  });

  it("fills the form with the market defaults, ready to adjust and run", async () => {
    const scenario = (cost: string, growth: string, terminal: string) => ({
      cost_of_equity: cost,
      growth_rate: growth,
      terminal_growth_rate: terminal,
      payout_ratio: "0.5468",
    });
    const calls = routeFetch({
      "GET /companies/FFC/valuation-model-runs/latest": () => ({ latest_run: null, latest_is_current: false }),
      "GET /companies/FFC/valuation-model-runs/defaults": () => ({
        forecast_years: 5,
        scenarios: {
          bear: scenario("0.2063", "0.04", "0.04"),
          base: scenario("0.1863", "0.08", "0.05"),
          bull: scenario("0.1663", "0.12", "0.06"),
        },
        note: "Market defaults market-2026-11-30: ...",
      }),
    });
    renderWithQueryClient(<ValuationModels symbol="FFC" scope="consolidated" />);
    await screen.findByText("No model run in this scope yet.");

    fireEvent.click(screen.getByRole("button", { name: "Fill with market defaults" }));
    await vi.waitFor(() =>
      expect((screen.getByLabelText("Base: Cost of equity (%)") as HTMLInputElement).value).toBe("18.63"),
    );
    expect((screen.getByLabelText("Bear: Growth in the forecast years (%)") as HTMLInputElement).value).toBe("4");
    expect((screen.getByLabelText("Bull: Payout ratio (dividend discount) (%)") as HTMLInputElement).value).toBe(
      "54.68",
    );
    expect((screen.getByLabelText("Forecast years before the terminal value") as HTMLInputElement).value).toBe("5");
    expect(screen.getByDisplayValue("Market defaults market-2026-11-30: ...")).toBeDefined();
    const request = calls.find((c) => c.url.pathname.endsWith("/defaults"))!;
    expect(request.url.searchParams.get("scope")).toBe("consolidated");
    expect(calls.some((c) => c.method === "POST")).toBe(false); // filled, not run
  });

  it("says what is wrong before sending an incomplete form", async () => {
    const calls = routeFetch({
      "GET /companies/FFC/valuation-model-runs/latest": () => ({ latest_run: null, latest_is_current: false }),
    });
    renderWithQueryClient(<ValuationModels symbol="FFC" scope="consolidated" />);
    await screen.findByText("No model run in this scope yet.");

    fireEvent.change(screen.getByLabelText("Forecast years before the terminal value"), { target: { value: "5" } });
    fireEvent.click(screen.getByRole("button", { name: "Run the models" }));
    expect(screen.getByRole("alert").textContent).toBe("Base case: enter cost of equity as a percentage.");
    expect(calls.some((c) => c.method === "POST")).toBe(false);
  });
});
