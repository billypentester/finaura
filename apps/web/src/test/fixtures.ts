import type {
  CalculationRun,
  CalculationStatus,
  Company,
  MetricValue,
  PriceList,
  Statement,
  ThirdPartyValue,
} from "@finura/shared-types";

export const FFC: Company = {
  id: "c-ffc",
  symbol: "FFC",
  name: "Fauji Fertilizer Company Limited",
  sector: { code: "fertilizer", name: "Fertilizer" },
  listing_status: "listed",
  fiscal_year_end_month: 12,
  reporting_currency: "PKR",
  website: null,
  face_value: "10",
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
  provisional: false,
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
    provisional_count: 0,
    created_by: "api:test",
    created_at: "2026-10-30T08:00:00Z",
    values: [GROSS_MARGIN],
    ...overrides,
  };
}

export function status(overrides: Partial<CalculationStatus> = {}): CalculationStatus {
  return {
    fact_count: 40,
    latest_period_end: "2026-09-30",
    latest_run: run(),
    latest_is_current: true,
    ...overrides,
  };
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

export const VENDOR_REVENUE: ThirdPartyValue = {
  source: "scstrade",
  source_field: "Total Revenue",
  source_label: "Total Revenue",
  concept: "revenue",
  statement_scope: null,
  period_type: "annual",
  period_start: "2024-01-01",
  period_end: "2024-12-31",
  fiscal_label: "FY2024",
  value: "411250000000",
  unit: "monetary",
  currency: "PKR",
  precision: "10000000",
  note: null,
  source_url: "https://vendor.example/FFC",
  retrieved_at: "2026-10-30T08:00:00Z",
  scope_confirmed: false,
};

/** A SYNTHETIC annual income statement: one verified value, one third-party value, one gap. */
export function statement(overrides: Partial<Statement> = {}): Statement {
  return {
    symbol: "FFC",
    statement: "income_statement",
    title: "Income statement",
    statement_scope: "consolidated",
    frequency: "annual",
    currency: "PKR",
    columns: [
      { label: "FY2025", period_type: "annual", period_start: "2025-01-01", period_end: "2025-12-31" },
      { label: "FY2024", period_type: "annual", period_start: "2024-01-01", period_end: "2024-12-31" },
    ],
    sections: [
      {
        title: null,
        lines: [
          {
            key: "revenue",
            label: "Revenue",
            concepts: ["revenue"],
            emphasis: "item",
            cells: [
              { value: "483810000000", unit: "monetary", fact: null, third_party: null },
              { value: VENDOR_REVENUE.value, unit: "monetary", fact: null, third_party: VENDOR_REVENUE },
            ],
          },
          {
            key: "profit_after_tax",
            label: "Profit after tax",
            concepts: ["profit_after_tax"],
            emphasis: "total",
            cells: [null, null],
          },
        ],
      },
    ],
    ...overrides,
  };
}
