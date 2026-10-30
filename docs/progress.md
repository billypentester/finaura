# Progress

Last updated: 2026-10-30.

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
- [ ] CI workflow (`.github/workflows/ci.yml`) is written but has **not run**: the project is not in a git repository yet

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
- [x] API (`/api/v1/review-batches`) and CLI (`finura.cli review preview|show|apply|cancel|audit`) using the existing reviewer-token model. CLI tokens come from `FINURA_REVIEW_TOKEN` or a hidden prompt
- [x] Tests: 320 backend tests, including authorization, empty batches, duplicate submissions, stale previews (decided elsewhere, new conflict, re-extraction, expiry), invalid and warning-bearing candidates, rollback and audit completeness. End-to-end CLI run against the Docker PostgreSQL test database with synthetic data
- [ ] **No real value has been approved yet.** The first review is the user's: see [review.md](review.md#first-real-review-ffc-q1-2026-balance-sheet)

## Phase 3: Financial engine (in progress)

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
- [x] CLI `finura.cli prices --symbol X --days N [--save]` (any PSX symbol, stored only for registered companies) and API `GET /companies/{symbol}/prices`, `POST /companies/{symbol}/prices/refresh` (ingest role)
- [x] Tests on a mocked transport. **Live run** (2026-10-30): FFC and EFERT, 249 trading days each. Latest final prices on 29 Oct 2026: FFC 561.05, EFERT 198.07
- [x] Source decision recorded in [source-policy.md](source-policy.md). psxterminal.com was assessed as a secondary cross-check (annual HTML only; its API is disallowed by robots.txt)

### 3b. Valuation (not started)

Multiples, discounted cash flow, dividend discount, bear/base/bull scenarios
and sensitivity. The price input is now available. Valuation also needs
earnings and book value from reviewed statements.

### 3c. Dividend analysis (not started; blocked)

Needs dividend-per-share facts from the directors' report and notes, which
the extractor does not read yet, and annual reports for history.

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
- [ ] Step 2: automatic approval by corroboration (owner approved for new documents and the backlog)
- [ ] Step 3: any-stock coverage via the Sarmaaya results feed (owner chose FFC, EFERT, OGDC, MARI, PPL)
- [ ] Step 4: dividends; third-party figures as a labelled fallback for metrics (owner approved)

### More verified facts

Most metrics stay blocked until more of FFC's statements are reviewed. The
consolidated profit or loss and cash flow statements are next
([review.md](review.md)).

## Phase 7 (started early): web app connected to the backend (2026-10-30)

Everything the backend does today is available in the web app. The AI
analyst, saved conversations, valuation and dividends are not, because they do
not exist in the backend yet.

- [x] Sign-in with an API token, validated with the new `GET /api/v1/me` and kept in an httpOnly, SameSite=Strict cookie. A same-origin proxy (`/api/backend/*`) adds the token on the server; the browser never calls the API directly
- [x] Analyst view: `Analyze FFC`, `Price of EFERT`, `help`. Deterministic input parsing and exact company resolution (no guessing). Replies show the last final close (an intraday row is labelled), metrics from verified facts with their periods, and what evidence is missing
- [x] Company report: overview, verified financials by statement and period with per-value provenance, metrics with formulas, inputs, source pages and block reasons, price chart and history, evidence (documents, price source, calculation fingerprint). Recalculate and Refresh prices
- [x] Documents: list, upload, provenance, extraction jobs with live status and reconciliation checks, extract or re-extract, page text viewer
- [x] Review: candidates by status with evidence and issues; approve (note, explicit warning acknowledgement, errors block) or reject; batch preview and apply with the typed item count
- [x] New read-only endpoints: `GET /me`, `GET /documents/{id}/ingestion-jobs` (candidate counts in one query), `GET /companies/{symbol}/calculation-runs/latest` (says whether verified facts changed since the run)
- [x] Tests: 416 backend; 65 frontend (proxy security, sign-in, formatting, analyst flows, review rules). Checked against the real database through the production build: health, 401 without or with a wrong session, authenticated reads, path traversal (404), cross-site POST (403)
- [ ] Not tested in a real browser by an automated suite (no Playwright yet). Conversations are not saved (no chat backend yet)

## Phases 4 to 8

Phases 4 to 6 (research orchestration, evidence-backed reports, the AI analyst)
and 8 have not started. See [implementation-plan.md](implementation-plan.md).

## Known limitations

- Authentication is static bearer tokens (`FINURA_API_PRINCIPALS`, stored as SHA-256 hashes) with `ingest` and `review` roles. There are no user accounts yet. Reference endpoints (health, companies, metric definitions) stay public.
- Ingestion jobs run as in-process background tasks in a single API process. Celery and Redis arrive with Phase 4 orchestration.
- PyMuPDF (named in the original spec) is not used. It is AGPL-3.0 licensed. pdfplumber (MIT) and pypdfium2 cover extraction and rendering.
- Market prices come from Sarmaaya's unofficial beta API, used at the project owner's direction without a terms review ([source-policy.md](source-policy.md)). PSX Data Portal terms prohibit automated use without a licence.
- The web app signs in with an API token, not a user account. Anyone who can open the web app still needs a valid token.
- The web image build needs BuildKit (the default in Docker Desktop and current Docker Engine). It uses a cache mount for the pnpm store, because npm registry downloads from containers were very slow on the development machine (about 40 KB/s).
- Starlette emits a deprecation warning recommending `httpx2` for its test client. The tests still use `httpx`, which the spec requires for retrieval.
