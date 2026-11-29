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

### `sarmaaya_price_history` (permitted at the project owner's direction)
Sarmaaya price-history API (beta),
`https://beta-restapi.sarmaaya.pk/api/stocks/price-history/{SYMBOL}?days={n}`.

- **Decision (2026-10-30):** the project owner chose to use this source and asked
  that its terms not be reviewed. No terms or robots policy are published for
  the API host. `sarmaaya.pk/robots.txt` allows everything except one plans
  page. The source is recorded as `permitted` on that basis.
- **Returns:** daily price, volume and market capitalisation per PSX symbol, newest first.
- **Handling:**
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

#### `tickeranalysts` (permitted)
- `robots.txt` allows `/stocks/` pages and **disallows `/api/`**. Finura fetches only `https://tickeranalysts.com/stocks/{SYMBOL}` and reads the statements embedded in that page.
- Contents (FFC): consolidated income statements and balance sheets from 2003 to Q2 2026 (quarterly and annual), annual cash flows 2013–2025, broker target prices.
- Precision: rupees rounded to the nearest million (cash flows are given in millions). Quarters are discrete. Figures are **as originally reported**: FFC's Q2 2025 EPS is 14.28 there and 13.83 as restated in FFC's H1 2026 report.
- Definitions: total equity includes non-controlling interest and the revaluation reserve FFC prints outside its equity subtotal; profit before tax and tax are grouped differently around levies (profit after tax agrees). Only items that matched FFC's statement are mapped to concepts; "inventory" (FFC: stores and spares) and "long-term debt" (includes leases) are kept unmapped.

#### `psxterminal` (permitted)
- `robots.txt` **disallows** `/api/financials`, `/api/fundamentals`, `/api/dividends`, `/api/companies` and other `/api/` paths. Finura fetches only the HTML page `https://psxterminal.com/financials/{SYMBOL}`.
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
- **Integrated 2026-11-15** (`sources/scstrade.py`, owner: "go for it"). Finura loads both financials pages and requests the grids they use: `chart1` (annual income), `chart3` (annual balance sheet), `isq1`–`isq4` (discrete quarters with the comparative quarter) and `chart5`/`chart6` (quarter-end balance sheets). Zeros are skipped as "not reported"; costs are negated; EBITDA, operating profit, inventory, investments and paid-up capital are stored but not mapped; consolidated profit after tax is not mapped (owners' share).
- **2026-11-29:** depreciation and amortisation are mapped (`depreciation`, `amortisation`, positive as added back) for EV / EBITDA, and the yearly page's distributions grid (`chart2`) is read: cash dividend, bonus and right issues per fiscal year, as percentages of face value, for the year they were declared for (zeros kept: they mean "none"; no statement scope). Owner decision: use them to restate dividends per share for bonus issues. The yearly totals match sums of the market database's dated dividends exactly for FFC, EFERT, MARI and PPL; OGDC FY2026 differs (17.00 against 16.975). The grid lags: PPL's covers FY2021 to FY2025 only. psxterminal's "Depreciation & Amortization" is a broader cash-flow figure and stays unmapped.
- Because its figures are full precision, an exact match in a known scope can corroborate a candidate under policy `corroboration-v2` ([review.md](review.md#automatic-approval-by-corroboration)). Any difference sends the value to a person. It has errors of its own (FFC Q3 2026 profit before tax), which can block a value but never approve one.

#### `investify.pk` (assessed 2026-11-15, not integrated)
- `robots.txt` allows `/company/` pages (disallows `/api/v1/`, `/api/account/`, `/api/auth/` and `/settings`); content signal `ai-input=yes`.
- Terms on the page: market data under a PSX data licence held by Recube Technologies; "Free to view on Investify. Shown for viewing only, not for redistribution."
- `/company/{X}/fundamentals` holds per-share figures and ratios only (EPS annual, quarterly and YTD; DPS; book value per share; P/E; P/B; margins; ROE and ROA; liquidity and leverage; payout). There is no statement page.
- Its FFC figures equal scstrade's snapshot (EPS 58.44, P/E 9.74, ROE 31.41%, latest dividend 41.5), so the two likely share a data feed and are not independent of each other.
- Use: at most a cross-check for calculated ratios. It cannot check extracted line items.

#### `askanalyst.com.pk` (not used)
- `robots.txt` explicitly disallows `ClaudeBot` and `anthropic-ai`, among other AI agents (content signal `ai-train=no`). Not fetched and not integrated, like finhisaab.

#### `finhisaab.com` (not used)
- `robots.txt` explicitly disallows Anthropic's agents (`ClaudeBot`, `Claude-Web`, `anthropic-ai`) and forbids AI training through content signals. Not fetched and not integrated.

#### Sarmaaya stocks list and results announcements (assessed, not integrated)
- `https://beta-restapi.sarmaaya.pk/api/stocks` lists 511 PSX symbols with ISIN and Shariah status; `/api/announcements/result-announcements?from=&to=` lists results announcements with links to the official PDFs on `dps.psx.com.pk`.
- The PSX PDF for FFC's 9M 2026 results is byte-identical to the report the owner supplied, so it is the same evidence, not a second source. Finura now retrieves these PDFs, with the links taken from the owner's market database or Sarmaaya's report listing (below; see `psx_announcements`).

### Google Gemini API (the AI analyst, at the owner's direction, 2026-11-30)
- An outbound service, not a data source: Finura sends the question and the fact sheet built from the company brief (public company figures, Finura's calculated metrics and caveats) to `generativelanguage.googleapis.com`, and nothing else it holds. Nothing it returns becomes a fact; figures in answers are checked against the sheet.
- The owner's free-tier key is in `.env` (`FINURA_GEMINI_API_KEY`, not committed) and is sent in a header, never in a URL. On the free tier Google may use prompts and responses to improve its products; read the current Gemini API terms before sending anything private. Ollama (`FINURA_LLM_PROVIDER=ollama`) keeps everything on the machine.

#### PSX financials site (used at the owner's direction, 2026-11-30)
- `https://financials.psx.com.pk/annQtrStmts.php` (form POST `name=get_comp_data&smbCode=X`) lists every company's annual and quarterly filings back to 2013. The owner named it as the source for older reports (Sarmaaya's listing for newer ones).
- Only the listing is used. Its numeric ids are PSX document numbers, so the PDFs are downloaded from `dps.psx.com.pk/download/document/<id>.pdf` as for `psx_announcements`.
- No robots.txt on either host (checked 2026-11-30); both are behind DOSarrest, no login, no rate limits seen. One listing request per company, PDFs one at a time.
- Annual filings are whole annual reports (FFC 2023: 496 pages), which the extractor does not read well yet; `--quarterly-only` leaves them out.

#### Sarmaaya report listing (used at the owner's direction, 2026-11-29)
- `https://beta-restapi.sarmaaya.pk/api/stocks/reports/{SYMBOL}?year={year}` lists a company's quarterly (`QTR`) and annual (`ANN`) reports for the periods ending in that year, each with a link to the PSX PDF. The owner named it as the source for annual reports and earlier quarters.
- Only the listing is used: which reports exist, their period end and posting date, and the PSX link. The PDFs are downloaded from `dps.psx.com.pk` as for `psx_announcements`. Sarmaaya's `summary` field (its own model's reading of the directors' report) is not stored or used.
- Same API host as `sarmaaya_price_history`; read only on request (`finura.cli reports discover|fetch --source sarmaaya --years ...`), one request per year.
- On 2026-11-29 it listed reports from 2025 onwards only (2022 to 2024 came back empty) and was intermittently unreachable.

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
  verified TLS and in read-only sessions. Dividend history is read into
  `dividend_events` (step 4, 2026-11-15) as source `owner_market_database`,
  labelled third-party. Tests never connect to it: the test settings clear its URL.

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
  `dps.psx.com.pk/download/document/` path, whatever link the database holds.
- **Not a second source:** a report already on file for the same company and
  period end (for example the owner's upload) is not downloaded again, because
  the PSX copy of a report is the same evidence. Identical bytes are refused
  anyway.

## Sources still to assess (Phase 2 and Phase 6)

| Source | Needed for | Status |
|---|---|---|
| Fauji Fertilizer Company investor relations (`www.ffc.com.pk`) | Official FFC financial statements (fixture and live) | Not yet reviewed. Until it is, FFC reports are used only through manual upload by the user, and none are committed to the repository |
| Engro Fertilizers investor relations (`www.engrofertilizers.com`) | EFERT comparison | Not yet reviewed |
| PSX announcements (financial results PDFs) | Primary disclosures | Covered by the PSX terms above. Restricted |
| State Bank of Pakistan publications | Policy rate, macro context | Not yet reviewed |
| Pakistan Bureau of Statistics | Macro and industry statistics | Not yet reviewed |
