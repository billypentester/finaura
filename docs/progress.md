# Progress

Last updated: 2026-12-05.

What is left, in the recommended order, is in [pending.md](pending.md).

## Phase 1: Foundation (complete)

- [x] Monorepo: `apps/web`, `services/api`, `packages/shared-types`, `infrastructure/docker`, `docs`, `scripts`
- [x] Backend: FastAPI app factory, `FINURA_*` settings, JSON logging, request IDs, domain errors mapped to safe HTTP errors
- [x] PostgreSQL 16 via Docker Compose. Alembic initial migration. Upgrade, downgrade and re-upgrade verified. `alembic check` reports no drift
- [x] Schemas: sectors, companies, company aliases, sources, source documents, financial facts, fact verification events, research runs
- [x] Fact contract enforced in Pydantic and in DB `CHECK`/`UNIQUE` constraints (tested both ways)
- [x] Evidence-status and research-run state machines with tests
- [x] Verified reference data: FFC and EFERT identities (PSX Data Portal, 2026-10-29). Source registry with the PSX terms review
- [x] API: `GET /api/v1/health`, `GET /api/v1/health/ready`, `GET /api/v1/companies`, `GET /api/v1/companies/resolve`, `GET /api/v1/companies/{symbol}`
- [x] Frontend: Next.js 16 App Router, strict TypeScript, Tailwind 4, shadcn/ui, TanStack Query, typed API client, backend status page
- [x] Shared API types generated from OpenAPI, with a drift check
- [x] Quality gates: Ruff, mypy strict, pytest (unit and integration), tsc, ESLint, Vitest, `next build`. One command: `scripts/check.sh`
- [x] Dockerfiles for the API and web app. `docker compose up` starts db, api (migrate, seed, serve) and web.
  Verified on Docker Desktop 28.3.3 (2026-10-29): db and api report healthy, web serves `/`, both app containers run as non-root,
  and CORS allows only `http://localhost:3000`
- [ ] CI workflow (`.github/workflows/ci.yml`) is written but has not been seen to run on GitHub yet

## Phase 2: Financial document ingestion (complete)

Acceptance criteria and evidence:

- [x] A permitted PDF can be registered and processed: `POST /documents` + `POST /documents/{id}/ingestion-jobs`, or `finura.cli ingest`. Sources whose policy is not `permitted` are refused (403).
- [x] Page-level provenance: every candidate keeps page number, printed line, label, note reference, column heading and table title. Original page text is stored per job in `document_pages`.
- [x] Candidates are normalized into the financial-fact schema (concept, value × scale, currency, unit, period, scope, statement, transformation steps) and checked against the same `FinancialFactCreate` contract.
- [x] Invalid or ambiguous values cannot silently become facts. Errors block approval, warnings need explicit acknowledgement, and only an approval creates a `financial_facts` row.
- [x] Review decisions are auditable (`candidate_review_events`, `fact_verification_events`).
- [x] Duplicate ingestion is safe: identical bytes return 409 with the existing id, and a document cannot be extracted twice.
- [x] Failures leave no partial records: pages, candidates and job status are written in one transaction, and failure is recorded separately.
- [x] No external AI, live market data or paid service is used.
- [x] Tests: 289 backend tests at the end of Phase 2 (unit and integration on PostgreSQL), including OCR with real Tesseract. mypy strict, Ruff, `alembic check`, frontend checks and the type-drift check all pass.
- [x] Manual ingestion guide: [ingestion.md](ingestion.md).

**Real FFC reports (2026-10-30):** the user supplied the Q1, H1 and 9M 2026
condensed interim reports. The H1 and 9M reports are fully scanned. All three
were ingested: 1,107 candidates, 603 ready for review, and 40 of 41
reconciliations passed. Results, cross-checks and the fixes the real layouts
needed are in [ingestion.md](ingestion.md#results-on-real-ffc-reports-2026-10-30).
No candidate has been approved yet.

## Milestone: controlled batch review (complete, 2026-10-30)

- [x] Preview a filtered set of eligible candidates (company, document, statement, scope, period type and end, concept). The preview stores the exact ids and per-candidate fingerprints, and decides nothing
- [x] Default approval batches hold only `pending_review` candidates without warnings. Warnings are included only when acknowledged by code. Decided and superseded candidates are never eligible
- [x] Explicit confirmation: same reviewer, a note, and the previewed item count. Previews expire and are refused if any candidate changed
- [x] All-or-nothing apply in one transaction through the existing single-candidate approval and rejection path. Duplicate applies are refused
- [x] Per-fact audit events with reviewer, time, decision, note, batch id and an evidence snapshot
- [x] API (`/api/v1/review-batches`) and CLI (`finura.cli review preview|show|apply|cancel|audit`) (the reviewer-token model of the time was removed on 2026-11-14; see [No authentication](#no-authentication-2026-11-14))
- [x] Tests: 320 backend tests, including authorization, empty batches, duplicate submissions, stale previews (decided elsewhere, new conflict, re-extraction, expiry), invalid and warning-bearing candidates, rollback and audit completeness. End-to-end CLI run against the Docker PostgreSQL test database with synthetic data
- [x] First real review done by the owner (2026-10-30). See [More verified facts](#more-verified-facts)

## Phase 3: Financial engine (complete, 2026-11-29)

### 3a. Metric calculation engine (complete, 2026-10-30)

- [x] Deterministic metrics from verified facts only: profitability, balance sheet, cash flow and growth. Formulas are kept as data (`calculations/definitions.py`, `GET /metric-definitions`)
- [x] Explicit blocking: missing, conflicting or derivation-impossible inputs, zero and negative denominators, non-positive growth bases, sector non-applicability, currency mismatch
- [x] Periods never mixed (quarter vs cumulative, opening vs closing balances). Returns are for the period and not annualized. Exact decimal arithmetic
- [x] Stored, reproducible runs per company and scope, with calculation version and input fingerprint. Unchanged inputs return the stored run. Every value lists its source facts, documents and pages
- [x] API (`POST /companies/{symbol}/calculation-runs`, `GET /calculation-runs/{id}`) and CLI (`finura.cli metrics`)
- [x] Tests: 381 backend tests at the end of 3a, including the calculation engine on edge cases and calculation runs on PostgreSQL
- [x] First real run: FFC consolidated, 40 verified facts, 10 metrics computed and 28 blocked with reasons. See [calculations.md](calculations.md#ffc-as-of-2026-10-30)

### Market prices (complete, 2026-10-30)

- [x] Sarmaaya price-history adapter: exact decimal parsing, strict validation, timeouts, retries only on transient failures, and safe error messages (HTTP 502 from the API)
- [x] `market_prices` storage with provenance. The current trading day is stored as not final (possibly intraday), and final prices are never overwritten (revisions are reported). Only registered companies are stored
- [x] CLI `finura.cli prices --symbol X --days N [--save]` (any PSX symbol, stored only for registered companies) and API `GET /companies/{symbol}/prices`, `POST /companies/{symbol}/prices/refresh`
- [x] Tests on a mocked transport. **Live run** (2026-10-30): FFC and EFERT, 249 trading days each. Latest final prices on 29 Oct 2026: FFC 561.05, EFERT 198.07
- [x] Source decision recorded in [source-policy.md](source-policy.md). psxterminal.com was assessed as a secondary cross-check (annual HTML only; its API is disallowed by robots.txt)

### 3b. Valuation (complete, 2026-11-29)

- [x] Valuation runs (`valuation/`, `val-0.1.0`): P/E on trailing twelve months and on the last fiscal year, price to book, market capitalisation and trailing dividend yield at the latest final price, with every input traced to a fact, vendor figure, dividend or the price. EV/EBITDA is blocked (depreciation and amortisation aren't extracted). Rules in [calculations.md](calculations.md#valuation-multiples-3b-first-part)
- [x] Face value on companies (PKR 10 for all five, from the PSX company pages); shares in issue = share capital / face value
- [x] CLI `finura.cli valuation --company X --scope S`, API `POST /companies/{symbol}/valuation-runs` and `GET .../valuation-runs/latest`, and a Valuation tab on the company page (provisional values marked †)
- [x] Prices stored for OGDC, MARI and PPL (248 days each); runs stored for all five companies in both scopes. FFC consolidated at PKR 569.12 (13 Nov 2026): trailing P/E 9.54× (provisional: FY2025 EPS is tickeranalysts'), price to book 2.97× and market capitalisation PKR 819.0bn from verified facts, dividend yield 8.79% (provisional). (2026-12-05: tickeranalysts has been retired and its figures deleted; see [Third-party sources changed](#third-party-sources-changed-2026-12-05))
- [x] Tests: 586 backend, 75 frontend
- [x] EV / EBITDA on the last fiscal year (`val-0.2.0`): scstrade's depreciation and amortisation are mapped (provisional). Annual inputs come from the last fiscal year only; an older year never stands in (the first val-0.2.0 runs used FFC's FY2022 and were replaced the same day). On 2026-11-29 it is blocked for all five: FFC's FY2025 profit before tax (vendors disagree), EFERT's and PPL's standalone share capital (not verified), and the oil and gas companies' borrowings (see [pending.md](pending.md))
- [x] Valuation models (`valuation/intrinsic.py`, `model-0.1.0`, 2026-11-29): discounted cash flow on the last fiscal year's free cash flow and dividend discount on trailing EPS × payout (owner decisions, 2026-11-29), two-stage, in bear, base and bull scenarios with the owner's assumptions stored per run, and sensitivity tables (cost of equity × terminal growth). Rules in [calculations.md](calculations.md#valuation-models-3b-second-part)
- [x] `valuation_model_runs` table (migration `f221a2c01377`), API `POST /companies/{symbol}/valuation-model-runs` and `GET .../latest`, CLI `finura.cli valuation-models --assumptions FILE`, and a form and results in the Valuation tab (prefilled from the latest run)
- [x] Analyst: `Value FFC` (also "valuation of", "fair value for") values the company at the latest price and reports the owner's latest model run; the analysis reply links to it. The company brief (`brief-0.2.0`) carries the latest model run, with its assumptions, and the dividend analysis
- [x] No model run is stored on the development data: the assumptions are the owner's to enter. (Superseded 2026-11-30: the owner chose market-based defaults, and seven runs were stored with them; see [Phase 5](#phase-5-started-the-ai-analyst-2026-11-29))

### 3c. Dividend analysis (complete, 2026-11-29)

- [x] scstrade's distributions grid (`chart2`): cash dividend, bonus and right issues per fiscal year as percentages of face value, stored for all five companies
- [x] `dividends/analysis.py` (`div-0.1.0`), worked out on read: dated dividends matched to the fiscal year they were declared for using scstrade's yearly totals, restated for bonus issues (owner decision, 2026-11-29), with payout, cover, yield on the latest price, years paid, consecutive years, cuts and dividend growth. Rules in [calculations.md](calculations.md#dividend-analysis-3c)
- [x] API `GET /companies/{symbol}/dividends/analysis?scope=` and a "By fiscal year" table on the Dividends tab
- [x] On the development data, every covered year matches for FFC, EFERT and MARI; OGDC's FY2026 (16.975 against 17.00) and PPL's FY2025 (5.5 against 7.50) don't. MARI's payout is 35 to 50% every year across its 800% bonus
- [ ] Official dividends per share (directors' report and notes) are not extracted; everything here is third-party

### FFC standalone accepted: corroboration-v4 (2026-11-29)

- [x] Owner decision: the standalone inference (`scope_inferred`) is accepted for FFC too. Policy `corroboration-v4` approved 115 FFC standalone values; FFC now has 348 verified facts (233 consolidated, 115 standalone)
- [x] All metric and valuation runs recalculated (both scopes, five companies)
- [x] Tests: 654 backend, 86 frontend

### Unlabelled balance-sheet totals (extractor 0.3.0, 2026-10-30)

- [x] Section totals printed without a label (total equity, current and non-current assets and liabilities) are named when arithmetic proves them, with a `subtotal_inferred` warning. New checks: total assets = non-current + current assets; total equity and liabilities = equity + liabilities sections (warning)
- [x] The three FFC reports were re-extracted; the 40 approved facts were kept. Total equity is a candidate for every balance-sheet date except 30 Sep 2026 consolidated (OCR damage). See [ingestion.md](ingestion.md#results-on-real-ffc-reports-2026-10-30)
- [x] Tests: 428 backend

### Third-party observations (step 1 of multi-source validation, 2026-10-30)

- [x] Companies: OGDC, MARI and PPL added (identities from their PSX pages, June fiscal year), with FFC and EFERT
- [x] `external_observations`: vendor figures with source, fiscal label, dated period, precision and definitional notes, kept apart from facts. Adapters for tickeranalysts (embedded page data) and psxterminal (HTML tables); both sites' `/api/` paths are disallowed and not used
- [x] Comparison on every candidate and verified fact: agrees within both figures' precision, differs, or matches the other scope. A source's scope for a company is inferred from at least three agreeing values. Shown in review rows, fact provenance and the company Evidence tab
- [x] API `GET/POST /companies/{symbol}/observations[/refresh]`, CLI `finura.cli observations --symbol X [--source] [--save]`
- [x] psxterminal stored for all five companies (722 values). tickeranalysts could not be reached from the development sandbox at the time; a dry run on a saved FFC page gave 42 agreements and 11 explained differences (equity definition, levies grouping, restated EPS)
- [x] Tests: 452 backend, 68 frontend
- [x] Superseded 2026-12-05: tickeranalysts was reached again and stored for the other four companies, then both tickeranalysts and psxterminal were retired at the owner's direction and their figures deleted. See [Third-party sources changed](#third-party-sources-changed-2026-12-05)
- [x] Step 2: automatic approval by corroboration (2026-11-14, see [below](#step-2-automatic-approval-by-corroboration-complete-2026-11-14))
- [x] Step 3: reports for all five companies (2026-11-15, see [below](#step-3-reports-for-all-five-companies-complete-2026-11-15))
- [x] Step 4: dividends and third-party figures as a labelled fallback for metrics (2026-11-15, see [below](#step-4-dividends-and-provisional-metrics-complete-2026-11-15))

### scstrade and corroboration-v2 (2026-11-15)

- [x] Sources assessed at the owner's request: scstrade (integrated), investify (ratios only, same feed as scstrade's snapshot; not integrated), askanalyst (robots.txt blocks Anthropic agents; not used). See [source-policy.md](source-policy.md)
- [x] scstrade adapter (`sources/scstrade.py`): annual and quarterly income statements and balance sheets in PKR thousands, with the scope the page states. Stored for all five companies (1,080 values). Mappings checked against verified facts and candidates: exact agreement on every mapped total except definitional differences and point errors
- [x] Policy `corroboration-v2`: an exact full-precision vendor figure in a known scope corroborates; warnings and disagreements still go to a person. First run approved 29 values (FFC 5, PPL 24); 227 more agree exactly but carry `scope_inferred`, `currency_inferred` or `subtotal_inferred` ([review.md](review.md#first-run-of-v2-2026-11-15))
- [x] Metric and valuation runs recalculated for all ten company scopes. The standalone scopes of EFERT, OGDC and MARI now compute 120 to 160 provisional metrics each from scstrade figures
- [x] Policy `corroboration-v3` (owner decision, 2026-11-15): `scope_inferred` accepted for EFERT, OGDC and MARI, and `currency_inferred` for EFERT. It approved 395 values (EFERT 254, OGDC 89, MARI 52). Verified facts: FFC 233, EFERT 254, PPL 131, OGDC 139, MARI 84
- [x] Tests: 614 backend, 75 frontend

### Step 4: dividends and provisional metrics (complete, 2026-11-15)

**Dividends**

- [x] `dividend_events`: cash dividends as the owner's market database lists them (source `owner_market_database`, access method `database`), with the source's row id, ex-date, dividend per share, face value and payout percentage. Stored exactly as reported; a stored event is never overwritten (a later, different value is reported as a revision) and events the source drops are kept and counted
- [x] Quality checks worked out when the events are read (`dividends/quality.py`), so they never go stale: `year_only_date` (ex-date 1 January, the source's placeholder; shown as "year only"), `payout_mismatch` (dividend per share isn't the payout percentage of face value), `possible_duplicate` (same amount within 14 days of an earlier event)
- [x] CLI `finura.cli dividends --symbol X [--save]`, API `GET /companies/{symbol}/dividends` and `POST /companies/{symbol}/dividends/refresh`, and a Dividends tab on the company page, labelled third-party with every issue explained
- [x] Stored for all five companies: FFC 30, EFERT 29, OGDC 31, MARI 18, PPL 23. 25 are year-only placeholders (2015 to 2019) and 1 is a possible duplicate (FFC, 7 Dec 2020); none has a payout mismatch
- [x] Tests: 556 backend, 72 frontend
- [ ] Bonus issues are not in the source, so earlier dividends per share are not adjusted for them. (2026-11-29: the dividend analysis restates them using scstrade's bonus issues; see [3c](#3c-dividend-analysis-complete-2026-11-29). The stored events stay as reported)

**Third-party figures in metrics** (rules in [calculations.md](calculations.md#third-party-figures-provisional-values))
- [x] Where an input has no verified fact (and can't be derived from verified facts), the engine uses the third-party figure the statement table shows for the scope, from a source whose scope is stated or evident. The value is `provisional`, its inputs name the observation and source, and the run counts provisional values. Sources that disagree beyond their rounding block the metric
- [x] `CALCULATION_VERSION` calc-0.2.0; the input fingerprint covers the third-party figures, so new vendor data makes the latest run out of date
- [x] Web app: provisional values are italic and marked † in the metric table and the overview (also in the analyst), with the vendor named in the inputs
- [x] All five companies recalculated, both scopes. FFC consolidated: 1,506 computed (1,413 provisional, mostly tickeranalysts' history back to 2003) and 93 from verified facts alone, as before. 18 FFC values are blocked because tickeranalysts and psxterminal disagree (FY2024 and FY2025 gross profit by about 5%, profit before tax by about 20%). EFERT has its first values (17, all provisional). (2026-12-05: both vendors' figures were deleted when they were retired; see [Third-party sources changed](#third-party-sources-changed-2026-12-05). These counts are a record, not today's state)
- [x] Tests: 567 backend, 73 frontend

### Step 2: automatic approval by corroboration (complete, 2026-11-14)

- [x] Policy `corroboration-v1` (`ingestion/auto_approval.py`): no errors; only `ocr_value` and `nil_value` warnings; the statement reconciles; corroborated by the same value in another document or a verified fact, or by an exact cross-report flow equation (Q1 + Q2 = H1); nothing disagrees (documents, facts, failed equations, vendors). Vendor agreement never corroborates. Rules in [review.md](review.md#automatic-approval-by-corroboration)
- [x] Approves through the existing single-candidate path as `policy:corroboration-v1`, with a note naming every corroboration and the usual evidence snapshot and fact history. All or nothing per run; a second run approves nothing new
- [x] Runs after every successful ingestion job (`FINURA_AUTO_APPROVAL_ENABLED`, on by default; a failure leaves candidates pending and the job succeeded) and from `finura.cli review auto --company X [--apply]`
- [x] Web app: the review page shows each pending candidate's corroborations and why it wasn't approved automatically; fact provenance shows who verified the fact and the approval note (API: `auto_approval` on candidates, `verification_history` on facts)
- [x] Tests: 506 backend (29 unit tests of the rules, 10 integration tests on PostgreSQL: preview, apply and audit rows, idempotency, rollback, document and vendor disagreement, cross-report arithmetic, the ingestion hook and its failure, the API), 67 frontend
- [x] FFC backlog previewed, then applied: 122 of 537 approved (balance sheet 34, profit or loss 86, cash flows 2). FFC metrics recalculated

### Step 3: reports for all five companies (complete, 2026-11-15)

- [x] Market database adapter (`reports/market_database.py`): PyMySQL over verified TLS (project CA), read-only sessions, a safe `market_database_unavailable` error. Tests never connect to it
- [x] `finura.cli reports discover|fetch --symbol X [--ocr]`, API `GET /companies/{symbol}/reports` and `POST /companies/{symbol}/reports/fetch`, and "Find new reports" in the company page's Evidence tab. A report already on file for the same company and period end (the owner's FFC uploads) is not fetched again; PDFs only from `dps.psx.com.pk/download/document/`. New source `psx_announcements`; documents are `retrieved` with their PSX link, date and period
- [x] Docker: the API container gets the market database URL and the CA file (read-only mount)
- [x] Extractor 0.4.0 for the new layouts: day-first dates ("30 September 2026", "30.09.2026"), unit lines inside dash rules, note columns without a readable heading, column headings of only a year (date from the title), "Amounts in thousand" (`currency_inferred`), nested and combined unlabelled totals (side-by-side balance sheets), revenue never negative, and oil and gas concepts in the taxonomy. FFC's three reports extract exactly as before (checked value by value)
- [x] Fetched: EFERT 4 (FY2025, Q1, H1, 9M 2026), OGDC 3 (Q3 FY26, FY26, Q1 FY27), MARI 2 (FY26, Q1 FY27), PPL 4 (H1, Q3 FY26, FY26, Q1 FY27). 126 reconciliation checks ran; none failed (the OGDC annual report ran none)
- [x] The corroboration policy approved 189 values on ingestion: PPL 107, OGDC 50, MARI 32 (balance sheets and opening cash repeated across reports). EFERT 0: every value carries `currency_inferred`, which needs the owner (see [pending.md](pending.md#5-review-backlog-decisions-owner)). The owner accepted it the same day: `corroboration-v3` approved 254 EFERT values (see [scstrade and corroboration-v2](#scstrade-and-corroboration-v2-2026-11-15))
- [x] Tests: 542 backend (market database query on SQLite, title dates, fetch with a mocked PSX, API, layout and subtotal rules), 70 frontend
- [ ] Reports before Feb 2026 and oil and gas lines in the statement templates: see [pending.md](pending.md). Since then: the oil and gas lines are in the templates (2026-11-15, [Standard company template](#standard-company-template-2026-10-30)), 2025 reports come from Sarmaaya's listing (2026-11-29) and 2019 to 2024 quarterlies from PSX's financials site (2026-11-30). Whole annual reports and oil and gas lines in the metrics are still open ([pending.md](pending.md#2-step-3-follow-ups-more-history-more-layouts))

### Standard company template (2026-10-30)

- [x] Every company shows the same line items in the same order. Income statement, balance sheet and cash flow tables come from fixed templates (`financials/statements.py`) with annual and quarterly views (`financials/fiscal.py`)
- [x] A cell holds the verified fact for the period or, where none exists, a third-party figure marked as such. Nothing is derived or estimated
- [x] Metric table: every defined metric by fiscal period, from the latest stored run, without calculating. The overview shows key annual figures
- [x] API `GET /companies/{symbol}/statements/{statement}?scope=&frequency=&periods=` and `GET /companies/{symbol}/metric-table?scope=`
- [x] Sector lines (2026-11-15): exploration and production companies (OGDC, MARI, PPL) also show royalty, operating expenses, transportation charges, exploration expenditure, finance and other income, workers' profit participation fund, development and production assets, exploration and evaluation assets and the decommissioning provision. Every company shows reserves and deferred employee benefits. A sector line appears for every company of its sector and no other

### Company brief (2026-11-15)

- [x] `GET /companies/{symbol}/brief?scope=` (`briefs/`, `brief-0.1.0`): the company's record in one fixed, machine-readable shape for the analyst and the coming AI layer. It holds:
  - identity and sector
  - coverage: verified facts, latest period, values pending review or blocked, documents
  - the latest final price
  - the three statements, annual (5 years) and quarterly (8 periods), in the standard template, each figure marked `verified` (with fact, document and page) or `third_party` (with source)
  - each metric's latest computed value, from the latest stored run
  - the latest valuation run
  - the 8 most recent dividend events with their issues
  - deterministic caveats (no facts, statements without figures, third-party figures, runs missing or out of date, provisional metrics, dividend issues)
  - the disclaimer
- [x] Read only: nothing is calculated, fetched or written. An out-of-date run is reported as a caveat. Without `scope`, the scope whose verified facts reach the latest period is used, then the one with more verified facts (consolidated when equal), as on the company page (brief-0.4.0, 2026-12-05; before, only the count decided, so FFC showed standalone figures that stop at Dec 2025)
- [x] No outlook, forecast or recommendation is generated. Those are for the AI layer (Phase 5), which must cite the brief's figures
- [x] On the development data: FFC consolidated is 228 verified facts and 210 third-party statement figures, with metrics current. OGDC consolidated has no income statement or cash flow figures (all its P&L values are still pending review), and its brief says so
- [x] Tests: 593 backend, 75 frontend (611 after scstrade)

### More verified facts

As of 2026-11-14: **228 verified FFC facts**, all consolidated.

- 106 reviewed by the owner from the Q1 2026 report: balance sheet at 31 Mar
  2026 and 31 Dec 2025 (50), profit or loss for Q1 2026 and Q1 2025 (26), and
  cash flows for the same quarters (30, including opening and closing cash).
- 122 approved by the corroboration policy from the H1 and 9M reports: the
  31 Dec 2025 balance sheet (34), profit or loss for Q2, H1, Q3 and 9M of 2026
  and 2025 (86), and opening cash (2).

415 candidates are still pending review: the standalone statements
(`scope_inferred`), inferred subtotals, and values only one report states (the
balance sheets at 30 Jun and 30 Sep 2026, H1 and 9M cash flows). The FFC
consolidated metric run now computes 93 values from these facts (38 before).

Later totals: FFC 348 after `corroboration-v4` (2026-11-29), then 702, and
1,812 for all five companies after Sarmaaya's listing (2026-11-29). No total
has been recorded since the reports of 2026-11-30 and 2026-12-05.

## Phase 7 (started early): web app connected to the backend (2026-10-30)

Everything the backend does today is available in the web app (valuation
and dividends since 2026-11-15 and 2026-11-29, the AI analyst since
2026-11-29). Saved conversations are not, because they do not exist in the
backend yet. Fetching reports from Sarmaaya's listing or PSX's financials site
is CLI only: "Find new reports" reads the owner's market database.

- [x] ~~Sign-in with an API token~~ (removed 2026-11-14). A same-origin proxy (`/api/backend/*`) forwards to the API; the browser never calls the API directly
- [x] Analyst view: `Analyze FFC`, `Price of EFERT`, `help`. Deterministic input parsing and exact company resolution (no guessing). Replies show the last final close (an intraday row is labelled), metrics from verified facts with their periods, and what evidence is missing
- [x] Company report: overview, verified financials by statement and period with per-value provenance, metrics with formulas, inputs, source pages and block reasons, price chart and history, evidence (documents, price source, calculation fingerprint). Recalculate and Refresh prices
- [x] Documents: list, upload, provenance, extraction jobs with live status and reconciliation checks, extract or re-extract, page text viewer
- [x] Review: candidates by status with evidence and issues; approve (note, explicit warning acknowledgement, errors block) or reject; batch preview and apply with the typed item count
- [x] New read-only endpoints: `GET /documents/{id}/ingestion-jobs` (candidate counts in one query), `GET /companies/{symbol}/calculation-runs/latest` (says whether verified facts changed since the run)
- [x] Tests: 416 backend; 65 frontend (proxy security, sign-in, formatting, analyst flows, review rules). Checked against the real database through the production build: health, 401 without or with a wrong session, authenticated reads, path traversal (404), cross-site POST (403)
- [ ] Not tested in a real browser by an automated suite (no Playwright yet). Conversations are not saved (no chat backend yet)

### Interface polish (2026-12-06)

From the owner's design brief; no figure, calculation or rule changed.

- [x] Design tokens (colours, spacing, type) and shared pieces: `components/evidence/figure.tsx` (figures with the provisional mark †, legend, unavailable values), `components/evidence/status-badge.tsx`, `components/stat.tsx`, `SectionHeader`; badge variants positive, warning, info and muted
- [x] Sidebar and shell: collapsible sidebar (remembered in the browser where storage works), content width capped
- [x] Company report: overview snapshot, key financials, price summary with a warning when the latest stored close is more than 7 days old, **Ask the analyst** (`/?company=FFC`); the Valuation tab's model presentation and the discounted cash flow's bases (above)
- [x] Analyst: the conversation is kept in the workspace layout while moving between pages (lost on reload; questions are never re-sent on their own)
- [x] Documents and review: each document shows its review state from its latest extraction, with filters and search. The API adds `DocumentRead.latest_extraction` (job status and candidate counts by status, two queries for any number of documents); the document's own `evidence_status`, set at registration and never updated, is no longer shown
- [x] Tests (2026-12-06, everything above in Phase 5 and here): 836 backend, 136 frontend; `next build` passes

## No authentication (2026-11-14)

The owner decided Finura has no login: it is a single-user local tool.

- [x] Backend: bearer tokens, roles, `GET /me`, `finura.cli token`, `FINURA_API_PRINCIPALS` and `FINURA_REVIEW_TOKEN` removed. Every write and review is recorded as `api:<FINURA_OPERATOR_NAME>` (here `api:bilal`, continuous with earlier audit rows). The CLI review commands use the same actor, so a batch previewed in the CLI can be applied in the web app. The "same reviewer applies the batch" rule is unchanged
- [x] Web app: sign-in page, session cookie and role-gated controls removed. The proxy still validates paths and refuses cross-site writes (CSRF protection)
- [x] Docker Compose still publishes the API and web app on `127.0.0.1` only
- [x] Tests: 467 backend, 65 frontend. Tests that only covered tokens and roles were removed; the operator actor and the same-reviewer rule are tested

## Owner's market database connected (2026-11-14)

- [x] Aiven MySQL `market` database reachable over verified TLS (project CA in `storage/certs/`, git-ignored)
- [x] Read-only user `finura_ro`: `SELECT` on market tables only, TLS required. Checked that it can't read user tables, can't write and can't connect without TLS
- [x] `FINURA_MARKET_DATABASE_URL` and `FINURA_MARKET_DATABASE_CA` in `.env` (not committed)
- [x] Contents and caveats documented in [source-policy.md](source-policy.md#owner-market-database-permitted-at-the-project-owners-direction-2026-11-14): dividends back to 2015 for all five companies, result, board-meeting and insider announcements from Feb 2026 with PSX PDF links, sectors, daily closes
- [x] Read by step 3 to find results reports (2026-11-15) and by step 4 for dividend history (2026-11-15)

## Reports from Sarmaaya's listing (2026-11-29)

- [x] `reports discover|fetch --source sarmaaya --years 2025-2026` lists reports from Sarmaaya's report listing (quarterly and annual, with the PSX PDF link) and fetches them through the same pipeline as the market database's announcements (`reports/sarmaaya.py`). See [source-policy.md](source-policy.md#sarmaaya-report-listing-used-at-the-owners-direction-2026-11-29)
- [x] Fetched 14 reports, mostly the 2025 quarters of all five companies. Verified facts went from 956 to 1,812, all approved automatically by corroboration (FFC 348 to 702, EFERT 254 to 425, MARI 84 to 259, OGDC 139 to 233, PPL 131 to 193)
- [x] Fix: unit declarations printed with a typographic quote ("Rupees ‘000") were not recognised, so every value in FFC's 2025 quarterlies was blocked as `missing_unit`. Re-extracted, they gave 308 approved values
- [ ] The listing has nothing before 2025, and full annual reports (FFC 608 pages, OGDC, MARI, PPL) are not read well. See [pending.md](pending.md#2-step-3-follow-ups-more-history-more-layouts). (Before 2025: PSX's financials site since 2026-11-30, below)

## Older reports from PSX's financials site (2026-11-30)

- [x] `reports discover|fetch --source psx-financials --years 2019-2024 [--quarterly-only]` lists a company's filings from PSX's financials site (`reports/psx_financials.py`), back to 2013, and fetches them through the same pipeline. The PDFs come from `dps.psx.com.pk/download/document/`, as for every other report; older filings with text ids (`FFC-ANNUAL-2013`) are left out. See [source-policy.md](source-policy.md#psx-financials-site-used-at-the-owners-direction-2026-11-30)
- [x] Annual filings there are whole annual reports, which the extractor does not read well yet; `--quarterly-only` leaves them out
- [x] The 2019 to 2024 quarterlies were fetched on 2026-11-30. OGDC's and MARI's needed extractor 0.5.0 (below)
- [x] Tests on a mocked listing (`test_psx_financials.py`)
- [ ] Filings before 2019 and the annual reports: see [pending.md](pending.md#2-step-3-follow-ups-more-history-more-layouts)

## Extractor 0.5.0 and corroboration-v5 (2026-12-05)

- [x] Extractor 0.5.0. A report that labels no statement consolidated presents one set, the company's own (OGDC's and MARI's 2019 to 2024 quarterlies, from before they had subsidiaries to consolidate): its unlabelled statements are read as unconsolidated with a `scope_single_set` warning. A statement whose unit line can't be read (OGDC's 2019 balance sheet) takes the unit every other statement in the document declares, with a `unit_inferred` warning. Rules in [ingestion.md](ingestion.md#how-values-are-normalized)
- [x] MARI's former name (Mari Petroleum Company Limited) is an alias, for its older reports
- [x] Policy `corroboration-v5` (owner decision, 2026-12-05): `unit_inferred` is accepted for every company (the exact match corroboration requires would catch a wrong scale, which is a thousandfold off), and `scope_single_set` for OGDC and MARI. stockanalysis and pyPSX are full-precision sources that can corroborate (below). Rules in [review.md](review.md#automatic-approval-by-corroboration)
- [x] Tests: the normalizer's single-set and borrowed-unit rules, and the policy's accepted warnings

## Third-party sources changed (2026-12-05)

- [x] tickeranalysts and psxterminal retired at the owner's direction (now `prohibited` in the source registry). Their figures were rounded (to PKR millions, or two decimals of a billion or trillion) and grouped their own way, and they reached the analyst's fact sheet as if exact. The adapters were removed and their stored figures deleted (9,112 and 722)
- [x] stockanalysis.com (`sources/stockanalysis.py`): S&P Global's figures in whole rupees, consolidated, annual and quarterly income statement, balance sheet and cash flow. Mapped only where its figures equalled verified facts for every company: among them operating cash flow, capital expenditure and borrowings. Stored for all five (FFC 761, EFERT 664, OGDC 596, MARI 663, PPL 600 values)
- [x] pyPSX (`sources/pypsx.py`): yearly standalone statements in PKR thousands, with an API key pair in `.env` only (`FINURA_PYPSX_KEY_ID`, `FINURA_PYPSX_SECRET_KEY`; Docker Compose passes them on). Mapped only where every comparison was equal. Stored for all five (FFC 598, EFERT 362, OGDC 494, MARI 375, PPL 450 values)
- [x] CLI `finura.cli observations --source scstrade|stockanalysis|pypsx` and the Evidence tab refresh cover the three sources. Tests use a synthetic vendor fixture instead of a real source's page format
- [x] Assessed, not integrated: bsl.com.pk (millions only), EODHD, IMF and SBP (no reachable PIB yield), Capital Stake (no key), margin.pk (robots.txt blocks AI agents). Owner decision: no PSX data licence is needed for now; revisit before any commercial launch. See [source-policy.md](source-policy.md)
- [x] Tests (2026-12-05, after the answer-quality work below): 744 backend, 111 frontend

## Phase 5 (started): the AI analyst (2026-11-29)

- [x] `llm/`: a provider-independent chat-model interface that streams reasoning and answer deltas, and an Ollama adapter (`FINURA_OLLAMA_BASE_URL`, `FINURA_OLLAMA_MODEL`, `FINURA_LLM_*`). Docker Compose points the API at the host's Ollama
- [x] `chat/`: the fact sheet (the company brief as about 2,000 tokens of labelled text: price, valuation, metrics, key statement lines, dividends, caveats), a system prompt that allows only those figures and no buy, hold or sell wording, and a checker that lists every figure in the answer the sheet (or the question) does not support
- [x] `POST /companies/{symbol}/chat` streams NDJSON (`thinking`, `answer`, then `done` with the checked answer and exactly what the model was given, or `error`). The brief is read before the model is called, so no database transaction stays open
- [x] Web: anything typed that is not a command and reads as a question goes to the analyst, about the company it names or the one discussed last. The reply streams the reasoning and answer, then shows the figures Finura could not check, the model, and the fact sheet
- [x] Tests with mocked models (labelled as mocked): adapter, checker, endpoint, streaming client, chat flows
- [x] Live on this machine's CPU (no GPU), the same FFC question: `qwen3:4b` took 15 minutes (4 to read the prompt, 8 reasoning) and hit the 2,048-token limit; `hermes3:3b` took 2.5 minutes. Both used only figures from the sheet. hermes3 attached some to the wrong lines (on EFERT it called gross-profit growth "gross margin increased by 148.84%") and drifted outside the facts (fertilizer prices), which the figure checker cannot catch: it checks that a number exists, not what it is said to be. Through the web proxy, hermes3's EFERT answer streamed token by token in 44 seconds
- [x] Gemini (2026-11-30): `llm/gemini.py` streams Google's Gemini API (key in a header, thought summaries as reasoning, retries only a failed connection, clear rate-limit message); `FINURA_LLM_PROVIDER=gemini|ollama` chooses. The owner chose `gemini-3.1-flash-lite` on the free tier: on the FFC question it answered in 2.2 seconds with correct labels and every figure supported (3.5 Flash Lite 2.9 s, more exhaustive; 3.5 Flash 72 s, thinks first; 3.8 Flash sent nothing for 270 s). Lite models have the largest free quota; each question is one request of about 3,000 tokens. One slip seen: a change since year end marked `[prov]` when it was not
- [x] Context for "is it undervalued?" (2026-11-30): the brief (brief-0.3.0) and fact sheet add each company's multiples at its last five fiscal year ends and its sector peers' latest runs, and Finura states where today's P/E, price to book and dividend yield sit against both (see [calculations.md](calculations.md#valuation-at-past-fiscal-year-ends-and-against-peers-2026-11-30)). Prices stored back to 2020 for all five. Asked "Is OGDC undervalued?", Gemini now answers from the comparison (lowest P/E of its three peers, above 3 of its last 5 year ends) and says a firm conclusion needs an intrinsic value. The analyst no longer says Finura cannot calculate intrinsic value; it explains what to enter. "Find…", "Calculate…" and "Estimate…" questions now reach the analyst
- [x] Market-based default assumptions (owner decision, 2026-11-30): 10-year PIB 12.63% + 6% premium, growth 8% for 5 years then 5%, each company's 3-year average payout; bear and bull around them. API `GET /companies/{symbol}/valuation-model-runs/defaults?scope=`, CLI `--defaults`, and "Fill with market defaults" on the Valuation tab. Seven model runs stored; the analyst now reports intrinsic value by model and case with its assumptions and gap to the price (brief-0.3.1). See [calculations.md](calculations.md#market-based-default-assumptions-owner-decision-2026-11-30)
- [x] Market defaults `market-2026-12-05`: the 10-year fixed-rate PIB cut-off yield, 12.85% at the 4 Nov 2026 auction (investify.pk's PIB calculator; SBP can't be reached from this machine), so the base cost of equity is 18.85% (bear 20.85%, bull 16.85%). Each run's note names the defaults it used
- [x] Gemini stalls (the free tier took from 2 seconds to no answer in 270): a request that sends nothing within 90 seconds (`FINURA_GEMINI_TIMEOUT_SECONDS`) is sent once more
- [x] Answer quality (2026-12-05), from an analyst rubric the owner supplied (adopted in part: the model has only the fact sheet, so the parts needing outside data or its own arithmetic were left out):
  - Brief-0.4.0: without `scope`, the scope whose verified facts reach the latest period is used (FFC now shows its consolidated statements to Sep 2026, not standalone ones ending Dec 2025). The web page chooses alike (`latest_period_end` on the calculation status).
  - Fact sheet: a line explaining period labels (Q3 alone, 9M cumulative) and the latest verified date; "not available" reasons in words ("no verified long-term borrowings at 2026-09-30"); metrics last calculable more than a year before the newest listed apart, not as current; quarterly cash flow and balance-sheet columns that only repeat a fiscal year left to the annual view.
  - Prompt: reported, calculated and interpretation kept apart; why a figure changed only when the facts show it, otherwise the drivers are named as missing; profit against cash ("needs a closer look", never wrongdoing); a low P/E or high yield is not good by itself; analysis order; past-date questions; a closing confidence line; a sector focus (fertilizer, exploration and production) naming the sector data Finura lacks (volumes, prices, production, reserves).
  - Gemini on FFC and OGDC, three questions each (quick analysis, undervalued, profit into cash): no unsupported figures in six answers; markers, data gaps and confidence lines present.
- [x] Analyst reliability (2026-12-05, from the valuation audit's P0 and P1; no calculation or valuation output changed):
  - Brief-0.5.0: valuation multiples and model values carry the period of their inputs (`period_*`, `period_label`: "FY2025", "12 months to 2026-03-31", "at 2026-03-31"); model values carry their breakdown and inputs, and the model run its sensitivity tables. All additive; runs stored before are read as they are.
  - Fact sheet: each multiple's period (FFC's trailing P/E is to 2026-03-31, EFERT's is FY2025, while the statements reach Sep 2026); the assumptions of every case from the run itself, the note only labelled as free text; each model's method and limitations, inputs, base, present values, terminal-value share (FFC base case 55.37%) and sensitivity endpoints; out-of-date runs and a run price older than the latest close said inline; peers' statement scope named in the comparison.
  - Prompt: periods named, no averaging of models or cases, no sensitivity cell as a value, model differences explained only from what the sheet states.
  - Checker: every figure is compared with an index of the sheet's figures (`chat/figures.py`) for value at the precision written, unit, metric, company, model, case, period and side of the price. Percentages and multiples are checked however small; figures copied from the question are reported apart. The API adds `figure_checks` (issue, message, what the facts attach to the number); `unsupported_figures` is unchanged. The hermes3 slip above ("gross margin increased by 148.84%") is now reported.
- [x] Valuation provenance (2026-12-06, from the valuation audit's P2; no formula, payout calculation, default or stored run changed): a model run records whether its rates are the market defaults (`defaults_version`) and where its payout came from (`payout_provenance`: entered, or the fiscal years, dividend records, distributions and EPS it was averaged from). Both are fingerprinted when used; the owner's own assumptions keep their model-0.1.0 fingerprint. A worked-out payout is from third-party dividends, so the dividend discount cases using it are provisional. `GET .../valuation-model-runs/latest` adds `stale_reasons` per model and the current `defaults_version`: changed dividends or EPS behind the payout leave the discounted cash flow current; newer defaults make runs made with older ones out of date. The defaults endpoint returns the provenance; the brief (brief-0.6.0) and fact sheet carry it. See [calculations.md](calculations.md#payout-provenance-and-out-of-date-model-runs-2026-12-06)
- [x] Free cash flow bases (2026-12-06, from the valuation roadmap's P3.1; the last-fiscal-year value, the dividend discount and every stored run unchanged): `valuation/fcf.py` works out the discounted cash flow's base five ways (last fiscal year, trailing twelve months, three- and five-year averages, normalised margin × trailing revenue), each blocked with its reason when a period is missing, irregular or not comparable, never filled from an older year. Deterministic checks (`fcf-checks-0.1.0`) flag unusual years, capital expenditure intensity, cash against profit and possible structural breaks; no average spans a break. The last fiscal year stays primary by policy (`dcf-base-0.1.0`); the others are valued and shown as alternatives for comparison. Runs record the policy (`assumptions.dcf_base`) and per-model fingerprints, so a historical cash flow change leaves the dividend discount current; runs made before show `dcf_bases_not_recorded` for the discounted cash flow only. No migration, `model-0.1.0` kept. API, brief-0.7.0, fact sheet, prompt, checker (an alternative's value given as the value is reported) and the Valuation tab updated. See [calculations.md](calculations.md#free-cash-flow-bases-and-checks-2026-12-06)
- [ ] Follow-ups that see earlier answers, tool calls, a saved report per company. See [pending.md](pending.md#6-phases-4-to-8)

## Phases 4 to 8

Phases 4, 6 and 8 have not started; Phase 5 has (above). See
[implementation-plan.md](implementation-plan.md).

## Known limitations

- There is no authentication (owner decision, 2026-11-14). Anyone who can reach `127.0.0.1:8000` or `:3000` on the machine can register documents and approve facts. Don't publish these ports on a shared network.
- Ingestion jobs run as in-process background tasks in a single API process; `finura.cli reports fetch` extracts in its own process. Celery and Redis are planned for Phase 4, which has not started.
- PyMuPDF (named in the original spec) is not used. It is AGPL-3.0 licensed. pdfplumber (MIT) and pypdfium2 cover extraction and rendering.
- Market prices come from Sarmaaya's unofficial beta API, used at the project owner's direction without a terms review ([source-policy.md](source-policy.md)). PSX Data Portal terms prohibit automated use without a licence; the owner decided on 2026-12-05 that none is needed for now, and to revisit before any commercial launch.
- Third-party figures (scstrade, stockanalysis, pyPSX) are refreshed by hand. pyPSX needs the owner's API key pair in `.env`. stockanalysis.com's host fails DNS lookups on the development machine.
- The valuation defaults' PIB yield is entered by hand in `valuation/defaults.py`: SBP's site refuses requests from the development machine.
- With `FINURA_LLM_PROVIDER=gemini`, the question and fact sheet go to Google's Gemini API, which on the free tier may use them to improve its products. Ollama keeps everything on the machine.
- The web image build needs BuildKit (the default in Docker Desktop and current Docker Engine). It uses a cache mount for the pnpm store, because npm registry downloads from containers were very slow on the development machine (about 40 KB/s).
- Starlette emits a deprecation warning recommending `httpx2` for its test client. The tests still use `httpx`, which the spec requires for retrieval.
