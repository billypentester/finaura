import type { CalculationRun, CalculationStatus, Company, MetricValue, PriceList } from "@finura/shared-types";

export const FFC: Company = {
  id: "c-ffc",
  symbol: "FFC",
  name: "Fauji Fertilizer Company Limited",
  sector: { code: "fertilizer", name: "Fertilizer" },
  listing_status: "listed",
  fiscal_year_end_month: 12,
  reporting_currency: "PKR",
  website: null,
  identity_status: "verified",
  identity_source_url: null,
  identity_verified_at: null,
};

export const GROSS_MARGIN: MetricValue = {
  metric_key: "gross_margin",
  name: "Gross margin",
  category: "profitability",
  unit: "ratio",
  formula: "gross_profit / revenue",
  status: "computed",
  period_type: "quarter",
  period_start: "2026-07-01",
  period_end: "2026-09-30",
  value: "0.3750000000",
  currency: null,
  reason_code: null,
  reason: null,
  inputs: [],
};

export function run(overrides: Partial<CalculationRun> = {}): CalculationRun {
  return {
    id: "run-1",
    company_id: FFC.id,
    statement_scope: "consolidated",
    calculation_version: "calc-0.1.1",
    input_fingerprint: "abc",
    fact_count: 40,
    computed_count: 1,
    blocked_count: 0,
    created_by: "api:test",
    created_at: "2026-10-30T08:00:00Z",
    values: [GROSS_MARGIN],
    ...overrides,
  };
}

export function status(overrides: Partial<CalculationStatus> = {}): CalculationStatus {
  return { fact_count: 40, latest_run: run(), latest_is_current: true, ...overrides };
}

export const PRICES: PriceList = {
  symbol: "FFC",
  source: "sarmaaya_price_history",
  attribution: "Price data: Sarmaaya (sarmaaya.pk)",
  items: [
    { trade_date: "2026-10-30", price: "563", currency: "PKR", volume: 10, market_cap: null, is_final: false, retrieved_at: "2026-10-30T08:00:00Z", source_url: "https://prices.example" },
    { trade_date: "2026-10-29", price: "561.05", currency: "PKR", volume: 10, market_cap: "807364001145.1", is_final: true, retrieved_at: "2026-10-30T08:00:00Z", source_url: "https://prices.example" },
    { trade_date: "2026-10-28", price: "549.1", currency: "PKR", volume: 10, market_cap: null, is_final: true, retrieved_at: "2026-10-30T08:00:00Z", source_url: "https://prices.example" },
  ],
};
