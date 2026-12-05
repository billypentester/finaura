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

The engine is in `services/api/src/finura/valuation/` (version `val-0.2.0`).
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
| EV / EBITDA (last fiscal year) | (Price × shares in issue + net debt) / EBITDA. Net debt as the metric engine defines it (gross borrowings − cash and bank balances) at the latest balance-sheet date. EBITDA = profit before tax − finance costs (printed negative) + depreciation + amortisation for the **last** fiscal year; an older year never stands in. Depreciation and amortisation come from scstrade (full precision, from the income statement disclosure), so the value is provisional. psxterminal's "Depreciation & Amortization" is a broader cash-flow figure (OGDC FY2025: 38.65bn against scstrade's 33.75bn) and is not used |

| Rule | Detail |
|---|---|
| Shares in issue | Share capital / face value, at the same balance-sheet date. Face values come from the PSX company pages (PKR 10 for all five). PPL's share capital includes its convertible preference shares, so its count is about 16,000 shares above the ordinary shares PSX lists |
| Dates | Only financial inputs dated on or before the price date are used |
| Not meaningful | Zero or negative EPS or equity blocks the multiple (`negative_denominator`) |
| Provisional | Any third-party input (vendor figure or dividend) makes the value provisional, as in the metric engine |
| Reproducibility | A run stores the price, the valuation version and a fingerprint of the price, the calculation inputs, the dividends used and the face value. The same inputs return the stored run (HTTP 200); a new final price or changed inputs give a new one (HTTP 201) |
| No advice | Values only; no buy, hold or sell wording |

## Valuation models (3b, second part)

`valuation/intrinsic.py` (version `model-0.1.0`). Two models, each valued in
every scenario the owner enters. The **owner enters the assumptions for each
run** (decision of 2026-11-15); Finura ships no default rates. Assumptions are
stored with the run, with an optional note on why.

```bash
cat > /tmp/ffc.json <<'JSON'
{"forecast_years": 5,
 "scenarios": {"base": {"cost_of_equity": "0.18", "growth_rate": "0.05",
                        "terminal_growth_rate": "0.04", "payout_ratio": "0.7"}},
 "note": "why these rates"}
JSON
uv run --env-file ../../.env python -m finura.cli valuation-models --company FFC --scope consolidated --assumptions /tmp/ffc.json
curl -s -X POST -H 'Content-Type: application/json' -d @/tmp/ffc.json \
  "http://localhost:8000/api/v1/companies/FFC/valuation-model-runs?scope=consolidated"
curl -s "http://localhost:8000/api/v1/companies/FFC/valuation-model-runs/latest?scope=consolidated"
```

The web app's Valuation tab has the same form (percentages), prefilled from the
latest run.

| Model | Base, grown and discounted |
|---|---|
| Discounted cash flow (equity) | The **last fiscal year's** free cash flow: operating cash flow + capital expenditure, as the metric engine defines it. Pakistani statements report operating cash flow after interest and tax paid, so this is cash to shareholders before net borrowing; it is discounted at the cost of equity and divided by shares in issue. Owner decision, 2026-11-29 |
| Dividend discount | Trailing-twelve-month EPS (as the P/E uses) × the payout ratio. Next year's dividend is EPS × payout × (1 + growth). Owner decision, 2026-11-29 |

| Rule | Detail |
|---|---|
| Two stages | The base grows at the scenario's growth rate for the forecast years (1 to 20), then at the terminal growth rate for ever (Gordon growth). Value = Σ base × (1 + g)^t / (1 + r)^t + base × (1 + g)^N × (1 + g_T) / (r − g_T) / (1 + r)^N |
| Timing | Year 1 is one year after the price date. No mid-year convention |
| Assumptions | Rates are fractions (0.18 is 18%), sent as strings, never floats. 0 < cost of equity < 1; growth rates between −100% and 100%; terminal growth below the cost of equity; 0 < payout ≤ 200%. Base case required; bear and bull optional |
| Blocking | A missing input blocks the model in every scenario, with the reason. A zero or negative base (free cash flow or EPS) is `negative_base`: not meaningful |
| Last year only | The base is the last fiscal year ending by the price date. If its figures are missing or disagree, the model blocks; an older year never stands in |
| Sensitivity | For each computed model, the base case's value per share for costs of equity ±1 and ±2 points (rows) by terminal growth ±0.5 and ±1 point (columns). Cells where the cost of equity isn't above terminal growth are left empty |
| Against the price | Each value also shows value per share / price − 1. Values only; no buy, hold or sell wording |
| Provisional | Any third-party input makes the value provisional. No company has a verified annual operating cash flow yet, so every discounted cash flow today is provisional |
| Reproducibility | A run stores the price, the assumptions as entered, the model version and a fingerprint of the price, inputs, face value and assumptions (0.18 and 0.180 are the same). The same fingerprint returns the stored run (HTTP 200) with its original note |

A one-year base is sensitive to lumpy capital expenditure: MARI's FY2026 free
cash flow is PKR 8.4bn (operating cash flow 104.9bn, capital expenditure
96.5bn), so its discounted cash flow is far below the dividend discount value.

## Market-based default assumptions (owner decision, 2026-11-30)

The owner chose defaults over entering assumptions company by company
(`valuation/defaults.py`, version `market-2026-12-05`; first `market-2026-11-30`). Each company can still
be run with its own on the Valuation tab ("Fill with market defaults" fills
the form to start from), via `GET /companies/{symbol}/valuation-model-runs/defaults?scope=`,
or with `finura.cli valuation-models --company X --scope Y --defaults`.

| | Bear | Base | Bull |
|---|---|---|---|
| Cost of equity | 20.85% | 18.85% | 16.85% |
| Growth, 5 forecast years | 4% | 8% | 12% |
| Terminal growth | 4% | 5% | 6% |

- **Cost of equity:** the 10-year fixed-rate PIB cut-off yield, 12.85% at the
  4 Nov 2026 auction (investify.pk's PIB calculator, since 2026-12-05; SBP is
  unreachable from the development machine; the first defaults used the 12.63%
  market yield of 27 Nov 2026 from Mettis Global), plus a 6% equity risk
  premium, with beta 1 for every company. CPI was 9.61% year on year in
  October 2026 and averaged 7.05% in FY26; the policy rate is 12%.
- **Payout (dividend discount only):** the company's own average over its last
  three fiscal years with a matched payout, capped at 100%. No defaults when
  no year has one (enter assumptions instead).
- **Updating:** when rates move, change the constants and `DEFAULTS_VERSION`;
  each stored run's note records the defaults it used.
- **First runs (2026-11-30):** stored for FFC, EFERT, OGDC, PPL and MARI where
  a payout exists (not FFC standalone, OGDC or PPL consolidated). Discounted
  cash flow computes only for OGDC standalone and MARI consolidated; elsewhere
  it is blocked by missing verified cash flow or share capital. Dividend
  discount values sit 34% to 86% below the prices: an 18.63% cost of equity
  against 8% growth is stricter than the market's pricing, and PPL keeps 90%
  of its earnings, which a dividend model cannot value.

## Valuation at past fiscal year ends and against peers (2026-11-30)

Context for "is it cheap?", worked out on read and shown in the company brief
(`valuation_history`, `peers`; brief-0.3.0) and the AI analyst's fact sheet.
Nothing is stored.

- **History (`valuation/history.py`):** for each of the last five fiscal years,
  the same engine as today's multiples values the company as at the year's
  end, with the last final close on or before it (at most 10 days earlier, for
  holidays) as that day's price. So P/E uses that year's own EPS, price to book
  the balance sheet at its end, and the dividend yield the year's dividends.
  Prices are stored back to 2020 (`finura.cli prices --days 2200 --save`).
- **Peers:** the other companies of the same sector, each in its default scope
  (the one whose verified facts reach the latest period, then the one with more
  of them; brief-0.4.0), from their latest stored valuation runs (marked when a
  run is out of date).
- **Comparison (`chat/facts.py`):** for P/E (trailing), price to book and
  dividend yield, today's value against its own year-end range ("now above 3
  of those 5") and its rank among the peers ("the lowest of 3"). Finura states
  these so the model does not have to work them out.

## Dividend analysis (3c)

`dividends/analysis.py` (version `div-0.1.0`), worked out whenever it is read
(`GET /companies/{symbol}/dividends/analysis?scope=`, the Dividends tab, and
the company brief). Everything in it is third-party, so provisional.

Inputs: the dated cash dividends from the owner's market database (year-only
placeholders and likely duplicates left out), scstrade's distributions for each
fiscal year it covers (cash dividend, bonus issue and right issue as
percentages of face value, for the year they were **declared for**), annual EPS
in the scope (verified, else third-party), and the latest final price.

| Rule | Detail |
|---|---|
| Fiscal year of a dividend | A year's dividends are the run of consecutive dividends (in ex-date order), going ex from the year's start to the end of the sixth month after its end, whose sum is exactly scstrade's total. Those going ex after the year end must share one ex-date (the final, declared with the annual results), so the next year's first interim is never counted. The first covered year may start anywhere (when several runs add up, the one ending after the year end, with the final, is taken); each later year starts where the previous ended, so no dividend is skipped. No exact, unique run: the year is **unmatched** and nothing is calculated for it |
| After the last covered year | The dividends since are shown for the next year as **unconfirmed** (not checked against a total; they may include the following year's interims). Nothing is calculated from them |
| Bonus issues | Per-share figures are restated to today's share count. A bonus declared for year Y is taken as issued after Y's dividends and before Y's EPS was reported, so it divides the dividends of Y and earlier and the EPS of years before Y. MARI's 800% bonus for FY2024 fits: its payout stays 35 to 50% across it |
| Right issues | Not adjusted for; years before one carry a warning |
| Payout and cover | Restated dividend per share / restated EPS, and the inverse. Zero or negative EPS: not meaningful. A year without a dividend has no cover |
| Yield | The last complete matched year's restated dividend per share / the latest final price |
| Consistency | Years paid of the matched years, consecutive years paying back from the latest, cuts (a matched year below the one before), and compound yearly growth of the restated dividend from the first to the last matched year |

On 2026-11-29 every covered year matched for FFC, EFERT and MARI. Two years
are unmatched: OGDC's FY2026 dividends sum to 16.975 against scstrade's 17.00
(the market database has 4.225 on 6 Mar 2026), and PPL's FY2025 dividends sum
to 5.5 against 7.50 (an interim seems to be missing from the market database). FFC's FY2022 to FY2024 payout is blocked in the consolidated
scope because scstrade and tickeranalysts disagree on EPS.

## Not covered yet

- **Official dividends per share** from the directors' report and notes, which the extractor does not read; they would replace the third-party ones.
- **Multi-year trends:** need annual reports.
