# Financial calculations

Finura calculates metrics from **verified** financial facts: values a
reviewer approved (see [review.md](review.md)). Where no verified fact exists,
a third-party figure may stand in, and the result is then **provisional**
(see [Third-party figures](#third-party-figures-provisional-values)).
Calculations are deterministic: the same inputs and calculation version always
give the same results. Nothing is estimated, annualized or filled in. A metric
whose inputs are missing, conflicting or not meaningful is reported as
**blocked**, with the reason.

The engine is in `services/api/src/finura/calculations/`. Every formula is
listed in `definitions.py` and served at `GET /api/v1/metric-definitions`.

## Running it

```bash
cd services/api
uv run --env-file ../../.env python -m finura.cli metrics --company FFC --scope consolidated
uv run --env-file ../../.env python -m finura.cli metrics --company FFC --scope consolidated --all   # include blocked metrics and why
```

The API equivalent:

```bash
curl -s -X POST \
  "http://localhost:8000/api/v1/companies/FFC/calculation-runs?scope=consolidated"
curl -s http://localhost:8000/api/v1/calculation-runs/<run-id>
```

## Rules

| Rule | Detail |
|---|---|
| Inputs | Verified facts. Provisional, conflicted, stale and rejected facts never count, and unreviewed candidates are never used. Third-party figures stand in only where no verified fact exists (below) |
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
| Reproducibility | A run stores the calculation version (`calc-0.2.0`) and a fingerprint of its exact inputs, verified facts and third-party figures. Running again with unchanged inputs returns the stored run (HTTP 200). Changed inputs produce a new run (HTTP 201) |
| Provenance | Every computed value lists its inputs: concept, value, period, the fact ids, source document ids and page numbers, or the third-party observation ids and sources |

## Third-party figures (provisional values)

Owner decision (2026-10-30): where no official figure exists, a metric may use
a third-party one, labelled, never mixed silently with verified values.

| Rule | Detail |
|---|---|
| Which figures | The ones the statement tables show for the scope (`observations.fallback_values`), limited to sources whose scope for the company is stated or evident (at least three of their figures agree with ours in that scope). A figure whose scope is not evident is shown in the tables but never calculated with |
| Order | For each input: the verified fact; else its derivation from verified facts; else a third-party figure; else a derivation that uses one |
| Agreement | When several sources have the item, the most precise is used if they all agree within their rounding. If they disagree, the metric is blocked (`conflicting_input`) and the reason names each source's figure |
| Labelling | A value computed with any third-party input is `provisional` (marked † in the web app). Its inputs name the observation and the source. The run counts them (`provisional_count`, included in `computed_count`) |
| Becoming verified | When the facts are verified, the inputs change, so the next run uses them and the value is no longer provisional |

Third-party histories can reach further back than the scope evidence: for FFC,
tickeranalysts' annual figures start in 2003, while its consolidated scope is
evident only from recent years. Treat old provisional values with that in mind.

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

## Valuation multiples (3b, first part)

The engine is in `services/api/src/finura/valuation/` (version `val-0.1.0`).
A valuation run values one company in one statement scope at its latest
**final** price, using the same inputs as the metric engine (verified facts,
or third-party figures standing in for missing ones) and the third-party
dividend history.

```bash
uv run --env-file ../../.env python -m finura.cli valuation --company FFC --scope consolidated
curl -s -X POST "http://localhost:8000/api/v1/companies/FFC/valuation-runs?scope=consolidated"
curl -s "http://localhost:8000/api/v1/companies/FFC/valuation-runs/latest?scope=consolidated"
```

| Multiple | Formula and inputs |
|---|---|
| P/E (trailing twelve months) | Price / EPS for the twelve months to the latest year-to-date period: year to date + last fiscal year − the same months a year earlier (the full year when it is the latest). Lone quarters that don't start the fiscal year are never a base. EPS is `eps_basic`, else `eps_basic_and_diluted` |
| P/E (last fiscal year) | Price / the latest annual EPS |
| Price to book | Price / (total equity / shares in issue), at the latest balance-sheet date with both. Total equity includes any non-controlling interest |
| Market capitalisation | Price × shares in issue |
| Dividend yield (trailing twelve months) | Dividends per share with an ex-date in the 365 days to the price date / price. Year-only placeholders and possible duplicates are left out. Always provisional (third-party dividends) |
| EV / EBITDA | Blocked: depreciation and amortisation are not extracted yet |

| Rule | Detail |
|---|---|
| Shares in issue | Share capital / face value, at the same balance-sheet date. Face values come from the PSX company pages (PKR 10 for all five). PPL's share capital includes its convertible preference shares, so its count is about 16,000 shares above the ordinary shares PSX lists |
| Dates | Only financial inputs dated on or before the price date are used |
| Not meaningful | Zero or negative EPS or equity blocks the multiple (`negative_denominator`) |
| Provisional | Any third-party input (vendor figure or dividend) makes the value provisional, as in the metric engine |
| Reproducibility | A run stores the price, the valuation version and a fingerprint of the price, the calculation inputs, the dividends used and the face value. The same inputs return the stored run (HTTP 200); a new final price or changed inputs give a new one (HTTP 201) |
| No advice | Values only; no buy, hold or sell wording |

## Not yet in Phase 3

- **Valuation models** (discounted cash flow, dividend discount, bear/base/bull scenarios, sensitivity): assumptions are entered per run by the owner (decision 2026-11-15); see [pending.md](pending.md#3-3b-valuation).
- **Dividend analysis** (dividend per share, payout ratio, cover, yield): dividends per share are available as third-party data (`dividend_events`, step 4). Official figures are in the directors' report and notes, which are not extracted yet.
- **Multi-year trends:** need annual reports.
