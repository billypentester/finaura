# Financial calculations

Finura calculates metrics only from **verified** financial facts: values a
reviewer approved (see [review.md](review.md)). Calculations are deterministic:
the same facts and calculation version always give the same results. Nothing is
estimated, annualized or filled in. A metric whose inputs are missing,
conflicting or not meaningful is reported as **blocked**, with the reason.

The engine is in `services/api/src/finura/calculations/`. Every formula is
listed in `definitions.py` and served at `GET /api/v1/metric-definitions`.

## Running it

```bash
cd services/api
uv run --env-file ../../.env python -m finura.cli metrics --company FFC --scope consolidated
uv run --env-file ../../.env python -m finura.cli metrics --company FFC --scope consolidated --all   # include blocked metrics and why
```

The API equivalent needs any valid token:

```bash
curl -s -X POST -H "Authorization: Bearer $TOKEN" \
  "http://localhost:8000/api/v1/companies/FFC/calculation-runs?scope=consolidated"
curl -s -H "Authorization: Bearer $TOKEN" http://localhost:8000/api/v1/calculation-runs/<run-id>
```

## Rules

| Rule | Detail |
|---|---|
| Inputs | Verified facts only. Provisional, conflicted, stale and rejected facts never count, and unreviewed candidates are never used |
| One scope per run | A run covers either consolidated or unconsolidated (standalone) statements, never both |
| Periods | Ratio inputs must share the exact period. A quarter is never combined with a cumulative (6M/9M) figure. Balance-sheet inputs must share the same date |
| Conflicts | If two verified facts disagree on the same item and period, the metric is blocked (`conflicting_input`) |
| Signs | Values are used as printed. Costs, taxes, finance costs and capital expenditure are negative, so formulas say `-income_tax_expense`, and so on |
| Denominators | A zero denominator gives `zero_denominator`. A negative one gives `negative_denominator`, for example a margin on negative revenue, debt to negative equity, or cash conversion on a loss |
| Growth | Same period a year earlier (`_yoy`), the preceding quarter (`_qoq`, quarters only), or the last fiscal year-end (`_change_since_year_end`, balances). Growth from a zero or negative base gives `non_positive_base` |
| Returns | Return on assets and on equity use the period's profit over the average of the opening balance (the day before the period starts) and the closing balance. They are **for that period and not annualized** |
| Derived inputs | `total_equity` is used as reported. If it is not reported, it is derived as total equity and liabilities minus total liabilities, and the derivation is recorded in the inputs |
| Precision | Exact decimal arithmetic. Amounts are exact. Ratios and multiples are rounded half-even to 10 decimal places |
| Sectors | These industrial metrics are `not_applicable` to banks, insurers, modarabas and investment companies. Sector-specific metrics come in Phase 8 |
| Reproducibility | A run stores the calculation version (`calc-0.1.1`) and a fingerprint of its exact input facts. Running again with unchanged facts returns the stored run (HTTP 200). Changed facts produce a new run (HTTP 201) |
| Provenance | Every computed value lists its inputs: concept, value, period, the fact ids, source document ids and page numbers |

## Metrics

| Category | Metrics |
|---|---|
| Profitability | gross margin, operating margin, pre-tax margin, net margin, effective tax rate, interest coverage, return on average assets, return on average equity |
| Balance sheet | gross borrowings (excluding leases), net debt, net debt after short-term investments, borrowings to total assets, debt to equity, equity to total assets, current ratio |
| Cash flow | free cash flow (operating cash flow plus capital expenditure), operating cash flow to profit, capital expenditure to revenue |
| Growth | revenue, gross profit, profit after tax, EPS and operating cash flow (year on year and quarter on quarter); total assets and cash since the fiscal year-end |

## FFC as of 2026-10-30

40 verified facts: the consolidated balance sheet at 31 Mar 2026 and
31 Dec 2025. The run computes 10 values and blocks 28 (`calc-0.1.1`):

| Metric | 31 Dec 2025 | 31 Mar 2026 |
|---|---|---|
| Gross borrowings | PKR 84.46bn | PKR 83.25bn |
| Net debt | PKR 70.50bn | PKR 74.33bn |
| Net debt after short-term investments | PKR −128.53bn (net cash) | PKR −119.57bn (net cash) |
| Borrowings to total assets | 13.77% | 13.46% |
| Total assets since 31 Dec 2025 | | +0.84% |
| Cash and bank balances since 31 Dec 2025 | | −36.19% |

Why the rest are blocked:
- **Profit, margin, cash-flow and growth metrics:** FFC's profit or loss and cash flow statements have not been reviewed yet.
- **Equity-based metrics:** FFC prints neither a total equity line nor a total liabilities line in its consolidated balance sheet, so equity can be neither read nor derived.
- **Current ratio:** the current assets and current liabilities subtotals are unlabelled.

Short-term investments include government securities. Whether they count as
cash-like is a judgement, which is why net debt is shown both with and
without them.

## Not yet in Phase 3

- **Valuation** (multiples, DCF, dividend discount, scenarios, sensitivity): needs a share price. Finura does not fetch PSX prices, because PSX's terms prohibit it, so a price source must be decided first (see [source-policy.md](source-policy.md)).
- **Dividend analysis** (dividend per share, payout ratio, cover, yield): needs dividend-per-share facts. They are in the directors' report and notes, which are not extracted yet.
- **Multi-year trends:** need annual reports.
