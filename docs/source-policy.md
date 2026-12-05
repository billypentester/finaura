# Source access policy

Finura retrieves evidence only from sources whose terms permit the intended use.
Each source is registered in the `sources` table (seeded from
`services/api/src/finura/sources/reference_data.py`) with an `access_policy`:

| Policy | Meaning |
|---|---|
| `permitted` | Terms reviewed and the intended use is allowed. Automated retrieval may be implemented. |
| `restricted` | Use is limited (for example personal-use only, or a licence is required). No automated retrieval. |
| `prohibited` | Terms forbid the use. Never retrieved. |
| `under_review` | Not yet assessed. No automated retrieval. |

**Owner decision (2026-11-14):** this policy is guidance, not a blocker. Where
it would stop a task, the owner's direction wins and the decision is recorded
here. Finura still honours robots.txt and never bypasses access controls.

Rules that apply to every source:

- Never bypass authentication, access controls, rate limits or robots policies.
- Do not assume an API exists because a website shows the data.
- Record the retrieval timestamp, the source URL and the publication date for every document.
- Never present cached or fixture data as live.
- If a source is unavailable, mark the dependent information unavailable and say why.
- Manual upload is always available as a fallback. Uploaded documents go through the same pipeline.

The code enforces the policy: a document can be registered, and prices,
dividends or third-party figures stored, only under a source whose policy is
`permitted`.

## Summary

Every source Finura has registered, used or assessed, as of 2026-12-05. The
registered codes, policies and access methods are those in `reference_data.py`.

| Code | Used for | Access | Policy | Status |
|---|---|---|---|---|
| `manual_upload` | Documents the owner supplies | `manual_upload` | `permitted` | Active |
| `test_fixture` | Synthetic documents for tests | `fixture_file` | `permitted` | Active (tests only) |
| `psx_data_portal` | Company identity and face value, checked by hand | `http_html` | `restricted` | Reference only; nothing retrieved automatically |
| `psx_announcements` | Results PDFs from `dps.psx.com.pk` (official evidence) | `http_document` | `permitted` (owner, 2026-11-14) | Active |
| `owner_market_database` | Dividend history; results announcements with PSX PDF links | `database` | `permitted` (owner, 2026-11-14) | Active |
| `sarmaaya_price_history` | Daily prices | `public_api` | `permitted` (owner, 2026-10-30) | Active |
| `scstrade` | Third-party figures (PKR thousands): cross-checks and labelled stand-ins | `http_html` | `permitted` (owner, 2026-11-15) | Active |
| `stockanalysis` | Third-party figures (whole rupees, consolidated) | `http_html` | `permitted` (owner, 2026-12-05) | Active |
| `pypsx` | Third-party yearly figures (PKR thousands, unconsolidated) | `public_api` | `permitted` (owner, 2026-12-05) | Active; needs the owner's API key |
| `tickeranalysts` | Formerly third-party figures (rounded to millions) | `http_html` | `prohibited` | Retired 2026-12-05 |
| `psxterminal` | Formerly third-party figures (rounded) | `http_html` | `prohibited` | Retired 2026-12-05 |
| PSX financials site (not registered) | Listing of filings back to 2013; the PDFs are `psx_announcements` | HTTP form | Owner's direction, 2026-11-30 | Active (listing only) |
| Sarmaaya report listing (not registered) | Listing of reports from 2025; the PDFs are `psx_announcements` | Public API | Owner's direction, 2026-11-29 | Active (listing only) |
| Google Gemini API (not registered) | The AI analyst (outbound; not a data source) | API key | Owner's direction, 2026-11-30 | Active when `FINURA_LLM_PROVIDER=gemini` |
| investify.pk, bsl.com.pk, EODHD, IMF DataMapper, State Bank of Pakistan, Capital Stake, PSX Data Portal company pages, Sarmaaya stocks list | See each section | | Not registered | Assessed, not integrated |
| margin.pk, askanalyst.com.pk, finhisaab.com | | | Not registered | Not used: `robots.txt` disallows Claude's agents |

## Registered sources

### `manual_upload` (permitted)
User-supplied documents. The person registering a document is responsible for
having obtained it legitimately. The registration records who registered it
(`registered_by`) and any restrictions they state (`usage_restrictions`).
Finura does not download anything on its own for this source.

### `test_fixture` (permitted)
Versioned documents committed to the repository for deterministic tests. Facts
derived from them carry `origin = fixture` on their source document.

### `psx_data_portal` (restricted)
Pakistan Stock Exchange Data Portal, `https://dps.psx.com.pk`.

Terms of use were reviewed on 2026-10-29 (footer of the company pages):

- "You may print or download a single, unaltered, permanent copy or one temporary copy … for your personal, non-commercial use only … Use for any other purpose is expressly prohibited."
- "PSX & CS prohibit caching, unauthorized hypertext links … and the framing of any Content."
- Legal notice: "any dissemination, transmission, sale, and commercial use of Market Data feed (on a live or delayed basis), including … stock prices, bids/asks, volumes, index levels … without acquiring respective rights/license from the PSX is strictly prohibited."
- `dps.psx.com.pk/robots.txt` returns 404. `www.psx.com.pk/robots.txt` allows all paths except `/cgi-bin/`. The robots policy permitting crawling does not override the terms of use.

**Consequence:** Finura does not automatically retrieve or store PSX prices,
volumes or page content. The company identity facts in the registry (symbol,
legal name, sector, fiscal year end, website) were checked manually against the
PSX company pages. Only those facts and the page URL are stored. A market-price
adapter needs one of the following before Phase 6:

1. a PSX market-data licence or written permission, or
2. another licensed market-data provider, or
3. user-entered prices, labeled as user-provided, with their timestamp.

Until one of these exists, valuation runs that need a current price must report
the price as unavailable rather than estimate it.

- **Later:** prices come from `sarmaaya_price_history` (2026-10-30, the owner's
  direction), and the results PDFs from `psx_announcements` (2026-11-14). On
  2026-12-05 the owner decided no PSX licence is needed for now (see
  [the 2026-12-05 assessment](#psx-data-portal-pages-psx-data-licensing-marginpk-assessed-2026-12-05)).
  The registry still records this source as `restricted`, so no document can be
  registered under it and nothing is retrieved under it.

### `sarmaaya_price_history` (permitted at the project owner's direction)
Sarmaaya price-history API (beta),
`https://beta-restapi.sarmaaya.pk/api/stocks/price-history/{SYMBOL}?days={n}`.

- **Decision (2026-10-30):** the project owner chose to use this source and asked
  that its terms not be reviewed. No terms or robots policy are published for
  the API host. `sarmaaya.pk/robots.txt` allows everything except one plans
  page. The source is recorded as `permitted` on that basis.
- **Returns:** daily price, volume and market capitalisation per PSX symbol, newest first.
- **Handling:**
  - Fetched only on request (`sources/sarmaaya.py`, base URL `FINURA_SARMAAYA_BASE_URL`): `finura.cli prices --symbol X [--days N] [--save]` (1 to 3,650 days; without `--save` nothing is stored), `POST /companies/{symbol}/prices/refresh`, or "Refresh prices" on the company page.
  - Prices are stored in `market_prices` with source URL and retrieval time.
  - The current PSX trading day's row may be intraday, so it is stored with `is_final = false` and updated by later fetches.
  - Valuation uses only the latest **final** price.
  - Final prices are never overwritten. A changed value from the source is reported as a revision.
- **Caveats:**
  - Unofficial beta endpoint that may change or disappear.
  - The underlying data is PSX market data, so it is used for the owner's own analysis and not redistributed (see the PSX notice above).
- **Cross-check (2026-10-30):** market capitalisation ÷ price gives 1,439,023,262 FFC shares on every one of 249 days, matching the PSX company page.

### Third-party fundamentals (permitted at the project owner's direction, 2026-10-30)

The owner supplied these sources and asked for them to be used without a terms
review. robots.txt is still respected. Their figures are stored as **external
observations** (`external_observations`), never as facts: they corroborate or
contradict values read from company documents, and stand in for them only where
no official figure exists, labelled as third-party data.

The active ones are `scstrade`, `stockanalysis` and `pypsx`
(`observations/service.py`). They are read only on request:
`finura.cli observations --symbol X [--source scstrade|stockanalysis|pypsx] [--save]`,
`POST /companies/{symbol}/observations/refresh`, or the third-party refresh on
the company page's Evidence tab. Each fetch uses `FINURA_EXTERNAL_DATA_TIMEOUT_SECONDS`
and `FINURA_EXTERNAL_DATA_RETRIES`. tickeranalysts and psxterminal were retired
on 2026-12-05.

#### `tickeranalysts` (retired 2026-12-05, prohibited)
- **Retired at the owner's direction (2026-12-05)** with psxterminal: rounded figures, as originally reported, and vendor groupings misled the AI analyst. Its 9,112 stored figures were deleted and the adapter removed; the full-precision sources (scstrade, stockanalysis, pyPSX) cover the same items. The code stays registered as `prohibited`, so nothing can be fetched or stored under it. The notes below are kept as the record.
- `robots.txt` allows `/stocks/` pages and **disallows `/api/`**. Finura fetched only `https://tickeranalysts.com/stocks/{SYMBOL}` and read the statements embedded in that page.
- Contents (FFC): consolidated income statements and balance sheets from 2003 to Q2 2026 (quarterly and annual), annual cash flows 2013–2025, broker target prices.
- Precision: rupees rounded to the nearest million (cash flows are given in millions). Quarters are discrete. Figures are **as originally reported**: FFC's Q2 2025 EPS is 14.28 there and 13.83 as restated in FFC's H1 2026 report.
- Definitions: total equity includes non-controlling interest and the revaluation reserve FFC prints outside its equity subtotal; profit before tax and tax are grouped differently around levies (profit after tax agrees). Only items that matched FFC's statement are mapped to concepts; "inventory" (FFC: stores and spares) and "long-term debt" (includes leases) are kept unmapped.
- 2026-12-05: reachable again without a cookie; stored for EFERT (1,187 values from 2014), OGDC (2,097 from 2004), MARI (2,083 from 2003) and PPL (1,750 from 2003). The oil and gas companies' "cost of sales" is a small figure (OGDC FY2025 −2.2bn against revenue 401bn), not the statements' operating expenses, and trade receivables appear twice with different values for FY2022 to FY2025 (not stored).

#### `psxterminal` (retired 2026-12-05, prohibited)
- **Retired at the owner's direction (2026-12-05):** figures printed to two decimals of a billion or trillion (OGDC's total equity and liabilities "1.85T", about PKR 5bn either way) reached the AI analyst's fact sheet as if exact. Its 722 stored figures were deleted and the adapter removed. The code stays registered as `prohibited`. The notes below are kept as the record.
- `robots.txt` **disallows** `/api/financials`, `/api/fundamentals`, `/api/dividends`, `/api/companies` and other `/api/` paths. Finura fetched only the HTML page `https://psxterminal.com/financials/{SYMBOL}`.
- Contents: the last two fiscal years of income statement, balance sheet and cash flows, plus ratios, valuation, dividends and TTM panels (not yet read).
- Precision: two decimals of the printed scale ("483.81B" is ±PKR 5m, "1.85T" ±PKR 5bn). Vendor groupings differ from company statements (FFC FY2025 "Cash & Equivalents" 2.18B against 13.97B cash and bank balances), so only clearly defined totals are mapped. Its FY2025 figures for FFC also differ from tickeranalysts' (gross profit 141.6bn against 148.9bn).

#### `scstrade` (permitted at the owner's direction, 2026-11-15)
- No `robots.txt` (404, no restriction). Footer: "© Standard Capital"; data "for information only", no warranty.
- The snapshot page (`/stockscreening/SS_CompanySnapShot.aspx?symbol=X`) is server-rendered and holds derived figures (EPS, P/E, book value per share, margins, returns, payout).
- The yearly and quarterly financials pages (`SS_CompanySnapShotYF.aspx`, `SS_CompanySnapShotQF.aspx`) fill their tables from JSON that the page itself requests (`POST <page>/chart1`, `chart2`, `chart3`, `isq1`…`isq4`, body `{"sym": "X"}`). Some of those calls need the session cookie the page sets.
- Contents:
  - five fiscal years of income statement (sales, cost of sales, gross profit, EBIT, **depreciation, amortisation**, EBITDA, other income, finance cost, profit before tax, taxation, profit after tax, EPS)
  - a balance-sheet summary (cash, inventory, current assets, investments, fixed assets, total assets, current and non-current liabilities, paid-up capital, total equity)
  - distributions as a percentage of face value, with **bonus and right issues**
  - quarterly income statements with the comparative quarter
- Precision: **thousands of rupees**, i.e. full precision, not rounded to millions.
- Scope: one per symbol. FFC is labelled "Consolidated"; EFERT and OGDC carry no label and match the standalone statements.
- Checked against Finura (2026-11-15):
  - FFC consolidated balance sheet at 31 Dec 2025: 7 of 8 items equal verified facts to the thousand. Total equity is 366,742 higher, which is the "share in revaluation reserve of associates" (the 9M report's definition).
  - FFC Q1 2026 and Q1 2025 profit or loss: revenue, cost of sales, gross profit, other income, finance costs and profit before tax equal verified facts to the thousand.
  - EFERT standalone FY2025 (revenue, cost of sales, gross profit, tax) and OGDC standalone FY2026 (revenue, gross profit, tax, profit after tax) equal pending candidates to the thousand.
- Known defects:
  - Taxation is `0` in several periods where the report has tax (FFC FY2022, FY2024, FY2025, Q1 2025).
  - "Profit after tax" is the profit attributable to owners, not total profit.
  - Its figures are transcribed from the same reports, so a match shows Finura read the number correctly, not that the number is right.
- **Integrated 2026-11-15** (`sources/scstrade.py`, base URL `FINURA_SCSTRADE_BASE_URL`, default `https://www.scstrade.com`; owner: "go for it"). Finura loads both financials pages and requests the grids they use: `chart1` (annual income), `chart3` (annual balance sheet), `isq1`–`isq4` (discrete quarters with the comparative quarter) and `chart5`/`chart6` (quarter-end balance sheets). Zeros are skipped as "not reported"; costs are negated; EBITDA, operating profit, inventory, investments and paid-up capital are stored but not mapped; consolidated profit after tax is not mapped (owners' share).
- **2026-11-29:** depreciation and amortisation are mapped (`depreciation`, `amortisation`, positive as added back) for EV / EBITDA, and the yearly page's distributions grid (`chart2`) is read: cash dividend, bonus and right issues per fiscal year, as percentages of face value, for the year they were declared for (zeros kept: they mean "none"; no statement scope). Owner decision: use them to restate dividends per share for bonus issues. The yearly totals match sums of the market database's dated dividends exactly for FFC, EFERT, MARI and PPL; OGDC FY2026 differs (17.00 against 16.975). The grid lags: PPL's covers FY2021 to FY2025 only. psxterminal's "Depreciation & Amortization" is a broader cash-flow figure and stays unmapped.
- Because its figures are full precision, an exact match in a known scope can corroborate a candidate (since policy `corroboration-v2`; the current policy is in [review.md](review.md#automatic-approval-by-corroboration)). Any difference sends the value to a person. It has errors of its own (FFC Q3 2026 profit before tax), which can block a value but never approve one.

#### `investify.pk` (assessed 2026-11-15, not integrated)
- `robots.txt` allows `/company/` pages (disallows `/api/v1/`, `/api/account/`, `/api/auth/` and `/settings`); content signal `ai-input=yes`.
- Terms on the page: market data under a PSX data licence held by Recube Technologies; "Free to view on Investify. Shown for viewing only, not for redistribution."
- `/company/{X}/fundamentals` holds per-share figures and ratios only (EPS annual, quarterly and YTD; DPS; book value per share; P/E; P/B; margins; ROE and ROA; liquidity and leverage; payout). There is no statement page.
- Its FFC figures equal scstrade's snapshot (EPS 58.44, P/E 9.74, ROE 31.41%, latest dividend 41.5), so the two likely share a data feed and are not independent of each other.
- Use: at most a cross-check for calculated ratios. It cannot check extracted line items.
- 2026-12-05: `/company/{X}/quote` adds price, volume, free float and shares outstanding (FFC 1,439,023,262), still no statements. `/tools/pib-calculator` prints the latest fixed-rate PIB cut-off yields (auction of 4 Nov 2026: 2 years 12.79%, 3 years 12.638%, 5 years 12.8%, **10 years 12.85%**), a reachable source for the risk-free rate in the valuation defaults.

#### `stockanalysis` (stockanalysis.com, permitted at the owner's direction, 2026-12-05)
- Offered by the owner on 2026-12-05 (`/quote/psx/{X}/`). `robots.txt` disallows only `/e/` and `/p/` for all agents, so the quote and financials pages are allowed.
- Data source named on the page: **S&P Global Market Intelligence**, updated quarterly (FFC last updated 2026-10-30).
- The financials pages (`/quote/psx/{X}/financials/`, `.../balance-sheet/`, `.../cash-flow-statement/`, `?p=quarterly`) are server-rendered with the full figures embedded in the page data (`financialData`): five fiscal years plus TTM, or 20 quarters (back to Q4 2021 for FFC).
- Contents: income statement with segment revenue; a detailed balance sheet (cash, investments, receivables, inventory, net PP&E, current and long-term **debt**, leases, share capital, retained earnings, minority interest, **shares outstanding**); a full cash flow statement (**operating cash flow, capital expenditure, depreciation and amortisation**, dividends paid, debt issued and repaid, free cash flow); dividends per share.
- Precision: **whole rupees** (for example operating cash flow 53,550,844,000), i.e. full precision. The tables round to millions for display only.
- Scope: consolidated where the company has subsidiaries (FFC's includes the power and food segments). Not labelled; to confirm per company.
- Checked against Finura (2026-12-05): FFC's consolidated operating cash flow for Q1 + Q2 + Q3 2025 sums to 19,625,823,000 and capital expenditure to −13,819,064,000, both equal to the verified 9M 2025 facts to the rupee.
- Covers all five companies (EFERT January to December; OGDC, MARI and PPL July to June, annual through FY2026).
- Use: the first source of annual operating cash flow and capital expenditure for every company, and debt lines for MARI and PPL. Like scstrade, its figures are transcribed from the same reports.
- **Integrated 2026-12-05** (`sources/stockanalysis.py`, owner: "do all the 3 as you recommend"). Finura reads `/quote/psx/{X}/financials/income-statement/`, `.../balance-sheet/` and `.../cash-flow-statement/`, each annual and with `?p=quarterly` (six requests per company, no key), from the page's embedded `financialData`. The base URL is `FINURA_STOCKANALYSIS_BASE_URL` (default `https://stockanalysis.com`). Nulls, zeros and the trailing-twelve-months column are skipped; cost of revenue is negated; figures are whole rupees, precision 1. The scope is not stated, so it is left to the evidence (it reports consolidated figures).
- Mapped only where its figures equalled verified facts for every company (2026-12-05, 1,000+ comparisons, quarters summed for year-to-date facts): gross profit, cost of sales, share of profit of associates, profit after tax ("earnings from continuing operations"); cash and bank balances, total current assets, total assets, short-term, long-term and current-portion borrowings, leases, total current liabilities, deferred tax, total liabilities, non-controlling interest; operating, investing and financing cash flow, capital expenditure, dividends paid.
- Kept but not mapped, because they differ from the statements: revenue (MARI's 141bn against 177bn), profit before tax and tax (grouped differently around FFC's levies), finance cost (MARI FY2025), EPS, share capital (PPL's leaves out its preference shares), equity, net PP&E and receivables (grouped differently), and depreciation and amortisation (OGDC's 42.4bn against 37.0bn depreciation plus amortisation in scstrade). Also kept: EBITDA and shares outstanding.
- Stored 2026-12-05: FFC 761, EFERT 664, OGDC 596, MARI 663, PPL 600 values (FY2021 or FY2022 onwards; quarters from late 2021).
- The host's DNS resolver fails on stockanalysis.com on the development machine; the CLI was run there through a resolver workaround outside the product.

#### `pypsx` (permitted at the owner's direction, 2026-12-05)
- A broker-style trading API (`docs.pypsx.com`). Market data needs an API key pair sent in two headers (`PYPSX-API-KEY-ID`, `PYPSX-API-SECRET-KEY`); a free paper-trading key (`PK_...`, `https://paper-api.pypsx.com`) is enough. The owner created the key; it is in `.env` only (`FINURA_PYPSX_KEY_ID`, `FINURA_PYPSX_SECRET_KEY`). `docs.pypsx.com/robots.txt` does not restrict AI agents.
- Terms (from the docs): no reselling or redistributing bulk market data; pyPSX sells no PSX data licence.
- `GET /v1/fundamentals/{symbol}`: yearly balance sheet, income statement, cash flow, equity and ratios, one row per item and fiscal year, from 2003 for FFC. Amounts in rupees, all whole thousands (3,418 of 3,419 checked), so precision PKR 1,000. Costs positive.
- Scope: the companies' own (**unconsolidated**) statements, not stated. FFC's total assets at 31 Dec 2025 (437,485,133,000) and cash (8,343,408,000) equal the verified unconsolidated facts. It complements stockanalysis (consolidated).
- Checked against verified facts, annual-results candidates and scstrade (2026-12-05). Mapped, every comparison equal: revenue, profit after tax, finance cost; cash and bank balances, total assets, total equity, trade debts, trade payables, stock in trade, stores and spares; operating and financing cash flow. Kept unmapped: capital expenditure (MARI FY2025 16.6bn against 48.2bn), profit before tax and tax (OGDC FY2026 differs by 21.6m), current and total liabilities (MARI FY2022 differs from scstrade by 23.6bn), share capital (PPL's leaves out its preference shares), gross profit, cost of sales, EPS, dividends per share, share count.
- **Integrated 2026-12-05** (`sources/pypsx.py`): `GET {FINURA_PYPSX_BASE_URL}/v1/fundamentals/{X}` (default `https://paper-api.pypsx.com`), following `next_cursor` for at most 20 pages. The key pair is read from `FINURA_PYPSX_KEY_ID` and `FINURA_PYPSX_SECRET_KEY` (held as a secret) and sent only in the two headers; without both, a fetch fails with a message naming them. Zeros and nulls are skipped, costs are negated and ratios are not read. FFC 598, EFERT 362, OGDC 494, MARI 375, PPL 450 values stored. Its exact matches can corroborate standalone values (since `corroboration-v5`; see [review.md](review.md#automatic-approval-by-corroboration)).
- Also offered but not used yet: daily prices from 1998, corporate actions, and index history with members (the KSE-100, for a beta per company).

#### `bsl.com.pk` (assessed 2026-12-05, not integrated)
- Offered by the owner on 2026-12-05 (`/stocks/{X}/#financials`). `robots.txt` explicitly allows `/stocks/`, `/rates/` and the rest of the site to `ClaudeBot` and other AI agents; it disallows `/api/`.
- The stock page is server-rendered (Next.js) with its data embedded: annual income FY2020 to FY2025 or FY2021 to FY2026 (net sales, cost of sales, gross profit, operating profit, **EBITDA**, finance charges, other income, profit before tax, taxation, net profit, EPS), eight quarters of income and balance sheet (cash, short-term investments, trade debts, current assets, long-term investments, total assets, short- and long-term debt, liabilities, paid-up capital, reserves, equity), **total shares**, dividend history and per-share trend. No cash flow statement, and the annual balance sheet is empty for FFC.
- Precision: **millions of rupees**, so it could not corroborate a value under the current policy, which needs an exact full-precision match ([review.md](review.md#automatic-approval-by-corroboration)).
- Its FFC Q2 2025 EPS is 14.28 against 13.83 in the report, the same as tickeranalysts, so the two may share a feed.
- `/rates/` redirects to KIBOR only; there is no PIB yield for the valuation defaults.
- Use: at most a rounded cross-check, and a share count. stockanalysis.com covers the same lines at full precision.

#### Macro sources for the valuation defaults (assessed 2026-12-05, none integrated)
The defaults need the 10-year PIB yield (`valuation/defaults.py`), entered by hand today.
- **EODHD** (owner's free-plan key): macro indicators and government bond yields (`PK10Y.GBOND`) are refused ("Only EOD data allowed for free users"). The free plan gives end-of-day prices, the KSE-100 index and USD/PKR for one year, at 20 requests a day. The macro indicators are yearly World Bank series even on a paid plan.
- **IMF DataMapper** (`imf.org/external/datamapper`, JSON API `api/v1`): yearly World Economic Outlook series (GDP growth, inflation, debt) with forecasts, but no market interest rates. Every request from this machine, `robots.txt` included, gets the CDN's "Access Denied" (403).
- **State Bank of Pakistan** (`sbp.org.pk/economic-data`, EasyData): has the policy rate, PIB auction cut-offs and yields, which the defaults need. Every request from this machine gets "Access Denied" (403), `robots.txt` included.

#### PSX Data Portal pages, PSX data licensing, margin.pk (assessed 2026-12-05)
- **Owner decision (2026-12-05):** no PSX licence is needed for now; Finura may use the PSX websites' data freely. Revisit before any commercial launch (PSX's notice covers commercial and internal use).
- **`dps.psx.com.pk/company/{X}`** (no `robots.txt`): the server-rendered page holds a quote, an Equity profile (shares in issue, e.g. FFC 1,439,023,262; free float 791,462,794, 55%; face value), summary financials "powered by Capital Stake" (sales, profit after tax and EPS for four years and four quarters, in thousands; FFC's equal pyPSX's standalone figures, so likely the same feed) and links to the results PDFs Finura already fetches. Payouts and price history load from the portal's internal endpoints (`POST /company/payouts`, `/timeseries/...`); those are not used. Finura already reads the PDFs and face value; the share count could replace share capital ÷ face value.
- **`psx.com.pk` Data Services & Vending:** a legal notice that dissemination and commercial use of PSX market data, live or delayed (prices, volumes, index levels, PUCARS announcements), "whether in the form of internal consumption or third-party sale", needs a PSX licence (marketdatarequest@psx.com.pk). It lists the licensed local vendors, among them **Sarmaaya Financials** (Finura's price source; authorized to redistribute with PSX's approval), Recube Technologies (investify.pk), Mettis Global, Capital Stake and Margin AI.
- **`margin.pk`:** a PSX-licensed vendor, but `robots.txt` disallows `ClaudeBot` and `anthropic-ai`. Not used.

#### Capital Stake API and PUCARS (assessed 2026-12-05)
- **Capital Stake** (`capitalstake.com/docs`, API host `csapis.com`): a PSX-licensed commercial REST and WebSocket API (Bearer token, access by consultation; no public pricing). Annual and quarterly balance sheet, income statement and cash flow, ratios, shareholding pattern, payouts, announcements, analyst estimates, economic indicators. It powers the PSX Data Portal's summary financials, whose FFC figures equal pyPSX's, so it is probably not independent of pyPSX. `robots.txt` does not restrict AI agents. Not used: no key, and no free tier found.
- **PUCARS** (`pucars.psx.com.pk`): the login portal listed companies use to file announcements; there is no public data. The filings appear on the PSX Data Portal, which Finura already reads.

#### `askanalyst.com.pk` (not used)
- `robots.txt` explicitly disallows `ClaudeBot` and `anthropic-ai`, among other AI agents (content signal `ai-train=no`). Not fetched and not integrated, like finhisaab.

#### `finhisaab.com` (not used)
- `robots.txt` explicitly disallows Anthropic's agents (`ClaudeBot`, `Claude-Web`, `anthropic-ai`) and forbids AI training through content signals. Not fetched and not integrated.

#### Sarmaaya stocks list and results announcements (assessed, not integrated)
- `https://beta-restapi.sarmaaya.pk/api/stocks` lists 511 PSX symbols with ISIN and Shariah status; `/api/announcements/result-announcements?from=&to=` lists results announcements with links to the official PDFs on `dps.psx.com.pk`.
- The PSX PDF for FFC's 9M 2026 results is byte-identical to the report the owner supplied, so it is the same evidence, not a second source. Finura now retrieves these PDFs, with the links taken from the owner's market database or Sarmaaya's report listing (below; see `psx_announcements`).

### Owner market database (permitted at the project owner's direction, 2026-11-14)

A MySQL 8 database on Aiven (`market`) that the owner's funds application keeps
in sync from Sarmaaya and PSX. Every row carries `source = "sarmaaya"`, so it
is **third-party data**: it can corroborate or stand in for official figures
(labelled as such), but it is never a verified fact by itself.

- **Access:** the read-only user `finura_ro`, with `SELECT` on the market tables
  only and `REQUIRE SSL`. Finura verifies the server with the Aiven project CA
  (`FINURA_MARKET_DATABASE_CA`, kept under the git-ignored `storage/certs/`).
  The URL (`FINURA_MARKET_DATABASE_URL`) lives only in `.env`. The same
  database holds the funds application's users, sessions and portfolios;
  `finura_ro` cannot read them (checked: `SELECT` on `user` is refused, as are
  writes and connections without TLS).
- **Tables granted:** `stock_funds` (507 PSX stocks; `integration_id` is the
  symbol), `sectors`, `nav_history` (daily closes from Dec 2025; 229 days for
  FFC, EFERT and OGDC, fewer for MARI and PPL), `dividend_events` (ex-date,
  face value, payout %, dividend per share; 3,047 rows for 356 stocks),
  `corporate_announcements` with `result_announcements`,
  `board_meeting_announcements`, `insider_transaction_announcements` and
  `corporate_announcement_attachments` (links to PSX PDFs and images on
  `dps.psx.com.pk`), from Feb 2026.
- **Caveats found on 2026-11-14 and 2026-11-15:**
  - Every `ex_date` of **1 January** (2015 to 2019, about 200 stocks a
    year) is a placeholder, not a real ex-date: 1 January is a PSX holiday.
    Each such row may be a whole year's dividends. Finura keeps the row as
    reported, shows it as "year only" and flags it `year_only_date`.
  - Every row is `payout_type = 'dividend'`: bonus issues are not listed, so
    dividends per share before a bonus issue are not adjusted (MARI's fall
    from PKR 134 in 2024 to about PKR 21 after its bonus issue).
  - FFC lists PKR 2.55 on both 3 and 7 December 2020. Finura flags the later
    one `possible_duplicate` (same amount within 14 days).
  - FFC's three 2026 result announcements carry no dividend fields.
  - The result PDFs are the same PSX documents as the uploaded reports
    (see above), so they are not independent evidence.
- **Use:** `reports/market_database.py` reads result announcements (title,
  posting date, period ended, PDF links) to find new reports (step 3), over
  verified TLS and in read-only sessions. It is the default listing for
  `finura.cli reports discover|fetch` and the only one the API and the web app
  use; the PDFs it links are registered under `psx_announcements`. Dividend
  history is read into `dividend_events` (step 4, 2026-11-15) as source
  `owner_market_database` (registered with access method `database`, policy
  `permitted`), labelled third-party. Tests never connect to it: the test
  settings clear its URL.

### PSX company pages: face value (2026-11-15)

The face value of each covered company (PKR 10 for all five) was read once
from its PSX company page (`https://dps.psx.com.pk/company/<SYMBOL>`) and kept
in the company reference data, with the identity facts from the same pages.
No market data from those pages is stored.

### `psx_announcements` (permitted at the project owner's direction, 2026-11-14)

The financial-results PDFs companies file with PSX
(`https://dps.psx.com.pk/download/document/<number>.pdf`). They are the
companies' own reports, so they are official evidence, registered as
`retrieved` documents with their PSX link, announcement date and period end.

- **Terms:** the PSX terms (see `psx_data_portal`) restrict automated use. The
  owner accepted that for this purpose. `dps.psx.com.pk` publishes no
  robots.txt.
- **How:** only on request (`finura.cli reports fetch`, or "Find new reports"
  on the company page), one PDF at a time, and only from the
  `dps.psx.com.pk/download/document/` path (`FINURA_PSX_DOCUMENTS_URL_PREFIX`),
  whatever link the listing holds. The links come from one of three listings:
  the owner's market database (the default), Sarmaaya's report listing
  (`--source sarmaaya`) or PSX's financials site (`--source psx-financials`),
  all described in this file. Each PDF is registered as a
  `financial_results_announcement` with usage restrictions that point here.
- **Registry note:** the `terms_summary` in `reference_data.py` still says the
  links come from the owner's market database; the two other listings were
  added later (2026-11-29 and 2026-11-30).
- **Not a second source:** a report already on file for the same company and
  period end (for example the owner's upload) is not downloaded again, because
  the PSX copy of a report is the same evidence. Identical bytes are refused
  anyway.

### PSX financials site (used at the owner's direction, 2026-11-30)
PSX's own filings site, `https://financials.psx.com.pk`
(`FINURA_PSX_FINANCIALS_BASE_URL`). It is not a registered source: it only
lists filings, and the PDFs it points to are `psx_announcements`.

- `https://financials.psx.com.pk/annQtrStmts.php` (form POST `name=get_comp_data&smbCode=X`) lists every company's annual and quarterly filings back to 2013. The owner named it as the source for older reports (Sarmaaya's listing for newer ones).
- Only the listing is used (`reports/psx_financials.py`). Its numeric ids are PSX document numbers, so the PDFs are downloaded from `dps.psx.com.pk/download/document/<id>.pdf` as for `psx_announcements`. Older filings with text ids (`FFC-ANNUAL-2013`) are left out.
- The listing gives an annual filing's year only, so its period end is taken as the company's fiscal year end in that year. Half years are listed as "Quarterly". It does not say consolidated or standalone.
- Read only on request (`finura.cli reports discover|fetch --source psx-financials --years ...`). The web app and the API do not use it.
- No robots.txt on either host (checked 2026-11-30); both are behind DOSarrest, no login, no rate limits seen. One listing request per company (filtered by `--years` in Finura), PDFs one at a time.
- Annual filings are whole annual reports (FFC 2023: 496 pages), which the extractor does not read well yet; `--quarterly-only` leaves them out.

### Sarmaaya report listing (used at the owner's direction, 2026-11-29)
- `https://beta-restapi.sarmaaya.pk/api/stocks/reports/{SYMBOL}?year={year}` lists a company's quarterly (`QTR`) and annual (`ANN`) reports for the periods ending in that year, each with a link to the PSX PDF. The owner named it as the source for annual reports and earlier quarters.
- Only the listing is used: which reports exist, their period end and posting date, and the PSX link. The PDFs are downloaded from `dps.psx.com.pk` as for `psx_announcements`. Sarmaaya's `summary` field (its own model's reading of the directors' report) is not stored or used.
- Same API host as `sarmaaya_price_history` (`FINURA_SARMAAYA_BASE_URL`); read only on request (`finura.cli reports discover|fetch --source sarmaaya --years ...`, `reports/sarmaaya.py`), one request per year. The web app and the API do not use it. It is not a registered source: the PDFs it links are `psx_announcements`.
- On 2026-11-29 it listed reports from 2025 onwards only (2022 to 2024 came back empty) and was intermittently unreachable.

### Google Gemini API (the AI analyst, at the owner's direction, 2026-11-30)
- An outbound service, not a data source: Finura sends the question and the fact sheet built from the company brief (public company figures, Finura's calculated metrics and caveats) to `generativelanguage.googleapis.com`, and nothing else it holds. Nothing it returns becomes a fact; figures in answers are checked against the sheet.
- The owner's free-tier key is in `.env` (`FINURA_GEMINI_API_KEY`, not committed) and is sent in a header, never in a URL. On the free tier Google may use prompts and responses to improve its products; read the current Gemini API terms before sending anything private. Ollama (`FINURA_LLM_PROVIDER=ollama`) keeps everything on the machine.

## Sources still to assess (Phase 2 and Phase 6)

| Source | Needed for | Status |
|---|---|---|
| Fauji Fertilizer Company investor relations (`www.ffc.com.pk`) | Official FFC financial statements (fixture and live) | Not yet reviewed. Until it is, FFC reports come from the owner's uploads and, since 2026-11-14, from PSX (`psx_announcements`). None are committed to the repository |
| Engro Fertilizers investor relations (`www.engrofertilizers.com`) | EFERT comparison | Not yet reviewed |
| PSX announcements (financial results PDFs) | Primary disclosures | Covered by the PSX terms above. Retrieved since 2026-11-14 at the owner's direction (`psx_announcements`, above) |
| State Bank of Pakistan publications | Policy rate, macro context | 2026-12-05: every request from the development machine gets "Access Denied" (403); see the macro sources above |
| Pakistan Bureau of Statistics (`www.pbs.gov.pk`) | CPI, macro and industry statistics | 2026-12-05: reachable, `robots.txt` does not restrict AI agents. Not needed by any calculation yet |
| Mettis Global, Business Recorder, Topline, AKD, PACRA, VIS | News, broker research and target prices, credit ratings | 2026-12-05: `robots.txt` does not restrict AI agents (AKD and PACRA have none). Research PDFs are written for clients; not needed by any calculation yet |
| MUFAP, NCCPL, Ministry of Finance (`finance.gov.pk`) | Fund NAVs, clearing statistics, Economic Survey | 2026-12-05: `robots.txt` disallows Claude's agents. Not used |
