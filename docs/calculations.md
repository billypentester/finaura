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
| Reproducibility | A run stores the calculation version (`calc-0.2.0`, `CALCULATION_VERSION` in `definitions.py`) and a fingerprint of its exact inputs, verified facts and third-party figures. Running again with unchanged inputs returns the stored run (HTTP 200). Changed inputs produce a new run (HTTP 201) |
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

The sources today (since 2026-12-05) are all full precision:

| Source | Figures | Scope |
|---|---|---|
| scstrade | PKR thousands, yearly and quarterly | Stated on its pages |
| stockanalysis | Whole rupees (S&P Global data), yearly and quarterly | Not stated; left to the evidence (consolidated where a company has subsidiaries) |
| pyPSX | PKR thousands, yearly | Not stated; left to the evidence (the companies' own, standalone) |

Only items found equal to the companies' own statements are mapped from each
(see [source-policy.md](source-policy.md)). tickeranalysts and psxterminal
were used from 2026-10-30 and retired on 2026-12-05: their figures were
rounded (to millions, or to two decimals of a billion) and grouped their own
way, and that misled the AI analyst. Their stored figures were deleted, so no run made since uses them.

Third-party histories can reach further back than the scope evidence: pyPSX's
yearly figures start in 2003 for some companies, while the scope evidence comes
from recent years' verified facts. (The first example, on 2026-10-30, was
tickeranalysts' FFC history from 2003.) Treat old provisional values with that
in mind.

In the AI analyst's fact sheet, a third-party figure is marked `[3p]` and a
value calculated with one `[prov]`, with a legend at the top of the sheet
(`chat/facts.py`).

## Metrics

`definitions.py` holds 30 metrics: 18 formulas and 12 growth rates.

| Category | Metrics | Keys |
|---|---|---|
| Profitability (8) | gross margin, operating margin, pre-tax margin, net margin, effective tax rate, interest coverage, return on average assets, return on average equity | `gross_margin`, `operating_margin`, `pretax_margin`, `net_margin`, `effective_tax_rate`, `interest_coverage`, `return_on_assets`, `return_on_equity` |
| Balance sheet (7) | gross borrowings (excluding leases), net debt, net debt after short-term investments, borrowings to total assets, debt to equity, equity to total assets, current ratio | `gross_borrowings`, `net_debt`, `net_debt_after_short_term_investments`, `borrowings_to_total_assets`, `debt_to_equity`, `equity_ratio`, `current_ratio` |
| Cash flow (3) | free cash flow (operating cash flow plus capital expenditure), operating cash flow to profit, capital expenditure to revenue | `free_cash_flow`, `cash_conversion`, `capex_to_revenue` |
| Growth (12) | revenue, gross profit, profit after tax, EPS and operating cash flow, each year on year and quarter on quarter (10); total assets and cash and bank balances since the fiscal year-end (2) | `{concept}_growth_yoy` and `{concept}_growth_qoq` for `revenue`, `gross_profit`, `profit_after_tax`, `eps_basic_and_diluted` and `net_cash_from_operating_activities`; `total_assets_change_since_year_end`, `cash_and_bank_balances_change_since_year_end` |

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
| EV / EBITDA (last fiscal year) | (Price × shares in issue + net debt) / EBITDA. Net debt as the metric engine defines it (gross borrowings − cash and bank balances) at the latest balance-sheet date. EBITDA = profit before tax − finance costs (printed negative) + depreciation + amortisation for the **last** fiscal year; an older year never stands in. Depreciation and amortisation come from scstrade (full precision, from the income statement disclosure), so the value is provisional. stockanalysis's depreciation and amortisation is broader than OGDC's statements and stays unmapped. psxterminal's "Depreciation & Amortization" (retired 2026-12-05) was a broader cash-flow figure too (OGDC FY2025: 38.65bn against scstrade's 33.75bn) and was never used |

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
every scenario the run's assumptions give. At first the **owner entered the
assumptions for each run** (decision of 2026-11-15) and Finura shipped no
default rates. Since 2026-11-30 the
[market-based defaults](#market-based-default-assumptions-owner-decision-2026-11-30)
can fill them, and any run can still use its own. Assumptions are stored with
the run, with an optional note on why.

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
| Discounted cash flow (equity) | The **last fiscal year's** free cash flow: operating cash flow + capital expenditure, as the metric engine defines it. Pakistani statements report operating cash flow after interest and tax paid, so this is cash to shareholders before net borrowing; it is discounted at the cost of equity and divided by shares in issue. Owner decision, 2026-11-29. Since 2026-12-06 it is also valued on four other free cash flow bases, for comparison only ([free cash flow bases](#free-cash-flow-bases-and-checks-2026-12-06)) |
| Dividend discount | Trailing-twelve-month EPS (as the P/E uses) × the scenario's payout ratio. Next year's dividend is EPS × payout × (1 + growth). Owner decision, 2026-11-29 |

| Rule | Detail |
|---|---|
| Two stages | The base grows at the scenario's growth rate for the forecast years (1 to 20), then at the terminal growth rate for ever (Gordon growth). Value = Σ base × (1 + g)^t / (1 + r)^t + base × (1 + g)^N × (1 + g_T) / (r − g_T) / (1 + r)^N |
| Timing | Year 1 is one year after the price date. No mid-year convention |
| Assumptions | Rates are fractions (0.18 is 18%), sent as strings, never floats. 0 < cost of equity < 1; growth rates between −100% and 100%; terminal growth below the cost of equity; 0 < payout ≤ 200%. Base case required; bear and bull optional |
| Blocking | A missing input blocks the model in every scenario, with the reason. A zero or negative base (free cash flow or EPS) is `negative_base`: not meaningful |
| Last year only | The base is the last fiscal year ending by the price date. If its figures are missing or disagree, the model blocks; an older year never stands in |
| Sensitivity | For each computed model, the base case's value per share for costs of equity ±1 and ±2 points (rows) by terminal growth ±0.5 and ±1 point (columns). Cells where the cost of equity isn't positive, or isn't above terminal growth, are left empty |
| Against the price | Each value also shows value per share / price − 1. Values only; no buy, hold or sell wording |
| Provisional | Any third-party input makes the value provisional. On 2026-11-29 no company had a verified annual operating cash flow, so every discounted cash flow was provisional. Since 2026-12-06 a dividend discount case whose payout ratio was worked out from the company's dividends is provisional too: dividend records and distributions only come from third parties (see [payout provenance](#payout-provenance-and-out-of-date-model-runs-2026-12-06)) |
| Reproducibility | A run stores the price, the assumptions as entered, the model version and a fingerprint of the price, inputs, face value and assumptions (0.18 and 0.180 are the same). When the run used them, the assumptions also carry the defaults version and the payout's records, and both are fingerprinted. The same fingerprint returns the stored run (HTTP 200) with its original note |

A one-year base is sensitive to lumpy capital expenditure: MARI's FY2026 free
cash flow is PKR 8.4bn (operating cash flow 104.9bn, capital expenditure
96.5bn), so its discounted cash flow is far below the dividend discount value.

### Limitations of the intrinsic-value models

Both models are simple by design. Read their values with the assumptions and
the sensitivity table.

- **One year of free cash flow.** The discounted cash flow's value grows a
  single base: the last fiscal year's free cash flow (operating cash flow +
  capital expenditure), so one unusual year, such as MARI's FY2026 above,
  moves the value a lot. Since 2026-12-06 the averages, the trailing twelve
  months and a normalised margin are shown beside it with checks that flag
  unusual years, but they are alternatives, not the value
  ([free cash flow bases](#free-cash-flow-bases-and-checks-2026-12-06)).
- **Payout, not the dividend paid.** The dividend discount base is
  trailing-twelve-month EPS × the scenario's payout ratio. With the market
  defaults, that ratio is the average payout of the last three matched fiscal
  years. It is not the dividend actually paid over the last twelve months.
- **No cash added.** Neither model adds cash or short-term investments to the
  equity value. The discounted cash flow is the present value of free cash
  flow / shares in issue; the dividend discount is the present value of
  dividends per share.
- **No mid-year convention.** Each year's amount is discounted a full year at
  a time: year 1 is one year after the price date.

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
- **Bear and bull:** the cost of equity two points above and below the base
  (`CASES`); growth and terminal growth as in the table. Five forecast years
  in every case.
- **Payout (dividend discount only):** the company's own average over its last
  three fiscal years with a matched payout (`PAYOUT_YEARS`), capped at 100%
  (`MAX_PAYOUT`: a company cannot pay out more than it earns for ever), the
  same in every case. No defaults when no year has one (enter assumptions
  instead).
- **Updating:** when rates move, or the payout rule changes, change the
  constants and `DEFAULTS_VERSION`. Runs made with the old version then show as
  out of date (below) and keep what they used; running again stores a new run.
- **First runs (2026-11-30):** stored for FFC, EFERT, OGDC, PPL and MARI where
  a payout exists (not FFC standalone, OGDC or PPL consolidated). Discounted
  cash flow computes only for OGDC standalone and MARI consolidated; elsewhere
  it is blocked by missing verified cash flow or share capital. Dividend
  discount values sit 34% to 86% below the prices: an 18.63% cost of equity
  against 8% growth is stricter than the market's pricing, and PPL keeps 90%
  of its earnings, which a dividend model cannot value.

## Payout provenance and out-of-date model runs (2026-12-06)

From the valuation audit's P2. Nothing about how values are worked out
changed: not the payout average, the formulas, the market defaults or any
stored run.

**What a run records.** With the assumptions (`assumptions` in
`valuation_model_runs`, JSON, so no migration), a run made since 2026-12-06
stores:

- `defaults_version`: the market defaults its rates are, when the forecast
  years and every case's cost of equity, growth and terminal growth equal
  them; otherwise null (the owner's own rates).
- `payout_provenance`: `{"method": "entered"}` when every case's payout is the
  owner's own; otherwise `average_of_matched_years` with the payout ratio,
  whether it was capped at 100%, the defaults version whose rule worked it out,
  the dividend and distribution sources, the cases using it, and per fiscal
  year its payout ratio, declared dividend, bonus adjustment, dividend records
  (event id, ex-date, amount), distribution observations and EPS (value, fact
  or observation ids, third-party sources). `third_party` and
  `third_party_sources` say whether third-party figures are behind it.

Finura works this out itself when a run is made (`defaults.attribute`): a case
whose payout equals the company's current worked-out payout is recorded with
its records, and whatever the request says is not taken on trust. So the web
form, which posts numbers only, is recorded the same as the CLI's `--defaults`.
`GET .../valuation-model-runs/defaults` returns the same `defaults_version` and
`payout_provenance` alongside the assumptions. The analyst's fact sheet names
the years averaged, the dividend sources and which years' EPS is verified.

**Provisional.** Dividend records (the owner's market database) and the yearly
totals they are matched to (scstrade) are third-party, and no company
document's dividends are extracted. So every worked-out payout is third-party
and every dividend discount case using one is provisional, whether its EPS is
verified or not. A payout the owner enters is not.

**Fingerprint.** Before and after, a model run's fingerprint hashes the model
and valuation versions, every calculation input of the scope (with the
calculation version), the price row, the face value and the assumptions'
canonical JSON (sorted keys). Since 2026-12-06 that JSON also holds the
defaults version and the payout provenance when the run used them; record
order inside it is sorted, so neither key nor record order matters. The note,
who ran it and when are left out. For the owner's own assumptions nothing is
added, so their fingerprint is the one model-0.1.0 gave and stored runs still
match it.

**Out of date.** `GET .../valuation-model-runs/latest` keeps
`latest_is_current` and adds `stale_reasons` (each with the models it affects)
and the current `defaults_version`. A run is never rewritten; running again
stores a new one.

| Reason | Models | When |
|---|---|---|
| `model_version` | both | Made with another model version |
| `no_price` | both | No final price is stored any more |
| `inputs_changed` | both, or one model | The price, a calculation input or the face value changed (the fingerprint differs). For a run made since 2026-12-06, only the models whose own fingerprint changed ([below](#free-cash-flow-bases-and-checks-2026-12-06)) |
| `defaults_version` | both, or the dividend discount alone | Its rates are older defaults (both); or only its worked-out payout is (dividend discount) |
| `payout_changed` | dividend discount | The dividends, distributions or EPS behind its worked-out payout changed, or no payout can be worked out any more |
| `payout_not_recorded` | dividend discount | Made with the market defaults before payouts were recorded: its note names the defaults (`Market defaults market-…:`), which is how their version is read |
| `dcf_bases_not_recorded` | discounted cash flow | Made before the free cash flow bases (2026-12-06): its last-fiscal-year value is worked out as now, but the other bases and the checks are missing |
| `dcf_base_policy` | discounted cash flow | Made with another base policy or checks version |

A change to dividends alone leaves the discounted cash flow current. Runs made
with the owner's own assumptions before 2026-12-06 are current as long as
their inputs are. The 16 dev runs stored before then were all made with the
defaults, so their dividend discount shows `payout_not_recorded` until run
again.

## Free cash flow bases and checks (2026-12-06)

From the valuation roadmap's P3.1 (`valuation/fcf.py`, `dcf-base-0.1.0` and
`fcf-checks-0.1.0`). The discounted cash flow's value is still the one on the
last fiscal year's free cash flow, worked out exactly as before. Four more
bases are worked out beside it, each on its own, with deterministic checks on
the years they use. Nothing changed for the dividend discount.

### The five bases

Free cash flow is operating cash flow + capital expenditure (printed negative)
throughout, for each period, as the metric engine defines it.

| Base | How | Blocked when |
|---|---|---|
| `last_fiscal_year` (**primary**) | The latest fiscal year with cash flow by the price date | Its operating cash flow or capital expenditure is missing or disagrees; zero or negative. Unchanged from model-0.1.0, reasons included |
| `trailing_twelve_months` | For operating cash flow and capital expenditure alike: the latest period from a fiscal year start (Q1, 6M, 9M or a full year) + the last fiscal year − the same months a year earlier, as the trailing P/E does for EPS. When the latest such period is a full year, it is that year | Any of the three periods is missing (none stands in for another); zero or negative. Later periods that are not a year to date (discrete quarters) are flagged `later_periods_not_used`, not used |
| `three_year_average`, `five_year_average` | The mean of the latest three or five consecutive fiscal years' free cash flow, ending with the last fiscal year. A negative year counts as it is | A year is missing (`missing_period`: an older year never stands in); a period in the window is not a standard fiscal year (`incompatible_period`); two consecutive years are a possible structural break (`structural_break`) or cannot be compared (`comparability_unknown`); the mean is zero or negative |
| `normalized_fcf` | The mean of the latest five fiscal years' free cash flow margins (free cash flow / revenue, each year weighted the same) × trailing-twelve-month revenue (worked out as above, for revenue) | As the five-year average, and: a year's revenue is missing or not positive; trailing revenue cannot be worked out, or ends before the last fiscal year |

A base blocked for being zero or negative keeps its amount, so the bases can
be compared. Each base is valued with the run's assumptions (every case) and
gets its own sensitivity table. When shares in issue cannot be worked out,
every base is still worked out but none is valued.

### Checks (`fcf-checks-0.1.0`)

The checks look at the latest five fiscal years. They flag, never correct. No
AI model takes part in deciding whether years are comparable.

| Flag | Severity | Rule |
|---|---|---|
| `unusually_high_fcf`, `unusually_low_fcf` | warning | A year's free cash flow is 2× or more, or 0.5× or less, the median of the other years checked (needs 3 other years and a positive median) |
| `negative_fcf` | warning | A year's free cash flow is zero or negative |
| `capex_intensity_change` | warning | Capital expenditure / revenue doubles or halves from the year before and moves by 2 points of revenue or more |
| `fcf_profit_divergence` | warning | Free cash flow below 0.5× or above 2× profit after tax, or positive against a loss |
| `structural_break` | blocking | Total assets change by +40% / −29% or more year on year; or revenue by +50% / −33% or more when total assets are not available for both years to tell a price or volume change from a structural one |
| `revenue_step` | warning | Revenue changed by +50% / −33% or more while total assets did not: taken as prices or volumes, so the years stay comparable |
| `comparability_unknown` | blocking | Neither revenue nor total assets is available (and positive) for both of two consecutive years that both have free cash flow (only those pairs are compared) |
| `irregular_period` | blocking | Annual cash flow in the window for a period that is not a fiscal year ending in the company's year-end month (a changed year end, a short or long year) |
| `later_periods_not_used` | warning | The trailing twelve months: cash flow exists for later periods that are not a year to date |

"Blocking" means no average or normalised margin spans it; the last fiscal
year and the trailing twelve months are single periods and are not blocked by
a break. Thresholds are constants in `valuation/fcf.py`; changing one means a
new `CHECKS_VERSION`.

### Which base is the value (`dcf-base-0.1.0`)

The primary base is fixed by policy, never by which value is higher or lower,
and never chosen to bring a value nearer the price: it is the last fiscal year,
as since model-0.1.0. When it is blocked the discounted cash flow is blocked;
no other base stands in. The others are labelled alternatives "for comparison
only" in the API, the web app and the analyst's fact sheet, and the analyst is
told to give every one of them, blocked ones with why, when it mentions any.

A rule for choosing another base needs the owner's approval (see
[pending.md](pending.md#4-first-model-runs-owner)). The proposal, using only
what each base already records:

1. Use the last fiscal year unless it is flagged `unusually_high_fcf`,
   `unusually_low_fcf` or `negative_fcf`.
2. Then use the three-year average, if it is computed (complete, every
   boundary comparable, positive) and no more provisional than the last fiscal
   year; else the five-year average on the same terms.
3. Otherwise keep the last fiscal year, with its flags shown.

On 2026-12-06 that rule would change nothing for FFC (its FY2025 is flagged
only for cash below profit, and its averages are blocked by the FY2024 break)
and nothing for EFERT (no base can be valued: no share capital).

### Storage, fingerprints and out-of-date runs

No migration: everything is in the run's JSON columns.

- `assumptions.dcf_base`: the policy version, checks version and primary base.
  Part of the assumptions' canonical JSON, so part of the run's fingerprint;
  absent for runs made before, which keep their fingerprint.
- `results`: the primary discounted cash flow cases first, then the dividend
  discount, then the alternatives. Discounted cash flow entries add
  `base_method`, `primary` and `fcf_base` (label, amount, periods with their
  weights and figures, normalised margin, flags, comparability of each pair of
  years, why it is or is not primary). Every entry adds `model_fingerprint`.
  `computed_count`, `blocked_count` and `provisional_count` count the primary
  values only, as before.
- `sensitivities`: one per valued base, with `base_method`.
- **Per-model fingerprints** (`intrinsic.model_fingerprints`): both engine
  versions, the price, the face value, the forecast years and every case's
  rates, plus the model's own results' inputs (ids, values, periods, sources),
  statuses and reasons. The discounted cash flow adds its base policy and each
  base's periods, flags and boundaries; the dividend discount adds every case's
  payout and its provenance. When a run's fingerprint no longer matches,
  `/latest` values the models again with the run's assumptions and reports
  `inputs_changed` only for the models whose fingerprint changed: a new
  historical cash flow or revenue figure leaves the dividend discount current,
  a new EPS leaves the discounted cash flow current, a new price affects both.
  Runs made before have no per-model fingerprint, so both models go out of
  date together, as before.
- Stored runs are never rewritten. `MODEL_VERSION` stays `model-0.1.0`: the
  formulas did not change, and the new rules carry their own versions.

### FFC and EFERT on 2026-12-06 (market defaults, not stored)

Worked out with the market defaults `market-2026-12-05` at the 2026-12-04
close; no run was stored. FFC consolidated (price PKR 579.46):

| Base | Periods | Free cash flow | Bear | Base | Bull |
|---|---|---|---|---|---|
| Last fiscal year (primary) | FY2025 | PKR 27,474.0m | 117.84 | 161.97 | 235.11 |
| Trailing twelve months | 12 months to 2026-03-31 | PKR 65,303.1m | 280.09 | 384.99 | 558.83 |
| Three-year average | FY2023 to FY2025 | blocked: structural break FY2023 to FY2024 | | | |
| Five-year average | FY2021 to FY2025 | blocked: same break | | | |
| Normalised margin | FY2021 to FY2025 | blocked: same break | | | |

All FFC values are provisional (annual cash flow is stockanalysis's). The
primary's base case is the stored run's PKR 161.97, unchanged. The trailing
twelve months are Q1 2026 (−1,476.0m) + FY2025 (27,474.0m) − Q1 2025
(−39,305.1m); later quarters to 2026-09-30 exist only as stockanalysis's
discrete quarters, so they are flagged and not used. Revenue rose 126.7% into
FY2024 (standalone share capital also rose 11.9% at that year end) and FY2023
total assets do not resolve (the sources disagree), so the averages stop there. Flags: FY2021 and FY2022
unusually low and below half of profit; FY2023 and FY2024 unusually high;
FY2024 capital expenditure 3.3% of revenue against 8.7%; FY2025 free cash flow
0.32× profit.

Reconciled with the source statements: the FFC Q1 2026 report (page 10,
Rupees '000) prints operating cash flow 15,663,952 and (34,265,446), and fixed
capital expenditure (17,139,988) and (5,039,668), for Q1 2026 and Q1 2025: the
verified facts used. stockanalysis's quarters add up to the verified 9M 2025
(operating cash flow 19,625,823, capital expenditure (13,819,064), FFC
September 2025 report, page 11) to the thousand, and with its Q4 2025 to its
FY2025 figures.

EFERT consolidated: last fiscal year PKR 13,417.9m (FY2025), trailing twelve
months PKR 9,641.9m (to 2026-03-31), three-year average PKR 18,208.0m and
five-year average PKR 16,738.9m (both include FY2024's −13,174.3m), all
stockanalysis's; the normalised margin is blocked (no consolidated annual
revenue). None is valued: EFERT has no share capital in either scope, and no
market defaults in consolidated (no payout). Its years are comparable on total
assets alone. EFERT's standalone bases are all blocked (no annual capital
expenditure). EFERT has no verified cash flow since 2024 to reconcile with.

## Valuation at past fiscal year ends and against peers (2026-11-30)

Context for "is it cheap?", worked out on read and shown in the company brief
(`valuation_history`, `peers`; since brief-0.3.0, now brief-0.6.0) and the AI
analyst's fact sheet. Nothing is stored.

- **History (`valuation/history.py`):** for each of the last five fiscal years
  ending before today, the same engine as today's multiples values the company
  as at the year's end, with the last final close on or before it (at most 10
  days earlier, for holidays) as that day's price. A year without such a close
  is left out. It shows P/E on the last fiscal year, price to book and dividend
  yield: P/E uses that year's own EPS, price to book the balance sheet at its
  end, and the dividend yield the dividends that went ex in the twelve months
  to it. Prices are stored back to 2020
  (`finura.cli prices --symbol X --days 2200 --save`).
- **Peers:** the other companies of the same sector, each in its default scope,
  from their latest stored valuation runs (marked when a run is out of date).
- **Default scope (brief-0.4.0, 2026-12-05):** when no scope is asked for, the
  brief, the analyst and the web page use the scope whose verified facts reach
  the latest period, then the one with more verified facts; consolidated when
  both are equal. A scope whose verified facts stop at an older period no
  longer hides the current results. Before brief-0.4.0 it was the scope with
  more verified facts.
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
to 5.5 against 7.50 (an interim seems to be missing from the market database). FFC's FY2022 to FY2024 payout was blocked in the consolidated
scope because scstrade and tickeranalysts disagreed on EPS (tickeranalysts was
retired on 2026-12-05).

## Not covered yet

- **Official dividends per share** from the directors' report and notes, which the extractor does not read; they would replace the third-party ones.
- **Multi-year trends:** need annual reports.
