# Finura

Finura is an evidence-grounded fundamental research tool for companies listed
on the Pakistan Stock Exchange (PSX). Type `Analyze FFC` and you get an
analysis you can trace back to its sources. It is built from official financial
statements, deterministic calculations and a transparent valuation, and an AI
analyst explains it in plain English.

Four rules shape the design:

- **Numbers come from evidence, not from a model.** Every figure is a verified
  fact (with its document and page), a deterministic calculation over verified
  facts, or a third-party figure that is labelled as such.
- **The AI explains; it never supplies figures.** The analyst answers only from
  a fact sheet Finura builds. Each answer is checked, and any figure the sheet
  does not support is listed.
- **Gaps are shown, not filled.** A metric whose inputs are missing,
  conflicting or not meaningful is blocked, and the reason is given. Nothing is
  estimated silently.
- **Everything is reproducible.** Calculation, valuation and model runs are
  versioned and fingerprinted. Every review decision is audited.

Finura is a research tool. It does not place trades and does not issue buy,
hold or sell recommendations.

## Contents

- [Status](#status)
- [How it works](#how-it-works)
- [Repository layout](#repository-layout)
- [Getting started](#getting-started)
- [Configuration](#configuration)
- [Using the web app](#using-the-web-app)
- [The AI analyst](#the-ai-analyst)
- [Command line](#command-line)
- [Adding and refreshing data](#adding-and-refreshing-data)
- [API (v1)](#api-v1)
- [Data sources](#data-sources)
- [Development](#development)
- [Backup and recovery](#backup-and-recovery)
- [Known limitations](#known-limitations)
- [Documentation](#documentation)

## Status

As of 2026-12-05. The details are in [docs/progress.md](docs/progress.md), and
the remaining work, in order, is in [docs/pending.md](docs/pending.md).

| Phase | | State |
|---|---|---|
| 1 | Foundation: monorepo, API, database, web app, quality gates | Complete |
| 2 | Document ingestion: PDF extraction, OCR, candidate facts, review | Complete |
| 3 | Financial engine: metrics, valuation multiples, DCF and dividend discount, dividend analysis | Complete |
| 4 | Orchestration: end-to-end research runs, Celery and Redis | Not started |
| 5 | AI analyst: grounded, streamed answers with Gemini or Ollama | In progress |
| 6 | Live sources: freshness checks | Not started |
| 7 | Frontend: chat-first workspace and report tabs | In progress, started early (no saved conversations or browser tests yet) |
| 8 | Generalization: more companies, sector profiles, watchlists | Not started |

**Scope.** For now, Finura is a single-user personal tool. It covers five
companies in two sectors:

- Fertilizer: **FFC** and **EFERT**
- Oil and gas exploration and production: **OGDC**, **MARI** and **PPL**

Accuracy and validation come before breadth. When these five companies' figures
are fully validated, coverage widens to the KMI-30 and then the KSE-100.

## How it works

```
 PSX results reports (PDF)                 Third-party figures              Market data
 market database, Sarmaaya, PSX,           scstrade, stockanalysis,         Sarmaaya prices,
 or a manual upload                        pyPSX                            market-database dividends
          │                                        │                                │
          ▼                                        │                                │
 extract → normalize → validate/reconcile          │                                │
          │                                        │                                │
          ▼                                        ▼                                │
 candidate facts ──(corroborated: auto-approved / otherwise: human review)──┐       │
                                                                            ▼       ▼
                                   verified facts ─────────▶ metrics · valuation · dividend analysis
                                   (third-party figures fill gaps, marked provisional)
                                                                            │
                                                                            ▼
                                                            company brief (one fixed shape)
                                                                            │
                                                     ┌──────────────────────┴───────────────┐
                                                     ▼                                      ▼
                                         web app: company report                AI analyst: fact sheet →
                                         and the analyst's commands             Gemini / Ollama → figure check
```

1. **Ingestion.** A results report is registered with its provenance and
   content hash, then extracted with pdfplumber (and Tesseract OCR for scanned
   pages). Each statement value becomes a *candidate fact* that records its
   page, line, label, column and table. Statements are reconciled, for example
   total assets = non-current + current assets.
2. **Review.** A candidate becomes a *verified fact* only through approval.
   Approval happens automatically when the value is corroborated and nothing
   disagrees (policy `corroboration-v5`). Corroboration can come from another
   official document, an exact cross-report equation (Q1 + Q2 = H1), or an
   exact full-precision third-party figure. Otherwise a person approves it,
   singly or in an audited batch. See [docs/review.md](docs/review.md).
3. **Calculation.** Metrics (profitability, balance sheet, cash flow and
   growth) are calculated from verified facts with exact decimal arithmetic.
   Where no verified fact exists, a labelled third-party figure stands in and
   the value is marked *provisional* (†). Sources that disagree block the
   metric. See [docs/calculations.md](docs/calculations.md).
4. **Valuation.** Multiples (P/E, price to book, EV / EBITDA, dividend yield)
   are calculated at the latest final price and set against the company's own
   past fiscal year ends and its sector peers. Two intrinsic-value models,
   discounted cash flow and dividend discount, run in bear, base and bull
   cases with sensitivity tables. They use your own assumptions or the
   market-based defaults.
5. **Brief and analyst.** The company brief gathers statements, metrics,
   valuation, dividends, price and caveats into one read-only shape. The web
   app renders it, and the AI analyst answers questions from a compact text
   version of it.

## Repository layout

```
finura/
  apps/web/                 Next.js 16 App Router frontend (React 19, TypeScript strict, Tailwind 4, TanStack Query)
  services/api/             FastAPI backend (Python 3.12, SQLAlchemy 2, Alembic, PostgreSQL 16)
    src/finura/<domain>/    one package per domain (see below)
    migrations/             Alembic revisions
    tests/{unit,integration}
  packages/shared-types/    TypeScript API types generated from the backend's OpenAPI schema
  infrastructure/docker/    API and web Dockerfiles, PostgreSQL init scripts
  docs/                     architecture, calculations, ingestion, review, source policy, progress
  scripts/                  check.sh (every quality gate), generate-api-types.sh
  docker-compose.yml        db + api + web
```

Backend packages (`services/api/src/finura`):

| Package | Responsibility |
|---|---|
| `core/`, `db/`, `api/` | Settings, logging, errors; database session, seeding; versioned routers under `/api/v1` |
| `companies/`, `sources/` | Company registry and resolution; source registry, access policies and HTTP adapters (Sarmaaya, scstrade, stockanalysis, pyPSX) |
| `evidence/`, `financials/` | Stored source documents; the financial-fact contract, standard statement templates and fiscal periods |
| `extraction/`, `normalization/`, `validation/` | PDF reading and OCR in an isolated process; units, periods and the concept taxonomy; issues and reconciliation |
| `ingestion/` | Document storage, ingestion jobs, candidate facts, review decisions and batches, automatic approval by corroboration |
| `reports/` | Finding and fetching results reports (owner's market database, Sarmaaya, PSX financials) |
| `observations/`, `market/` | Third-party figures kept apart from facts; daily market prices |
| `calculations/` | Metric definitions (formulas as data), the deterministic engine and stored runs |
| `valuation/` | Multiples (`engine.py`), DCF and dividend discount (`intrinsic.py`), market defaults (`defaults.py`), history and peers |
| `dividends/` | Dividend events, quality checks and the analysis by fiscal year |
| `briefs/` | The company brief |
| `llm/`, `chat/` | Provider-independent model interface (Gemini, Ollama); fact sheet, prompt, figure checker and answer stream |
| `research/` | Research-run state machine (used by Phase 4) |

More detail is in [docs/architecture.md](docs/architecture.md).

## Getting started

### Prerequisites

| Tool | Version used |
|---|---|
| Docker with Compose and BuildKit (e.g. Docker Desktop) | Docker Desktop 28.3, Compose 5.6 |
| Python | 3.12 |
| [uv](https://docs.astral.sh/uv/) | 0.13.6 |
| Node.js | 24.13.1 (22.13 or later) |
| pnpm | 12.6.0 |
| Tesseract (optional, OCR of scanned pages) | 5.3 |
| Ollama (optional, local AI analyst) | any recent version |

### Quick start (everything in Docker)

```bash
cp .env.example .env          # set POSTGRES_PASSWORD (and the matching URLs)
docker compose up --build
```

- Web app: http://localhost:3000 (there is no sign-in)
- API: http://localhost:8000, with interactive docs at `/docs` outside production

Before serving, the API container applies migrations and loads the verified
reference data (`python -m finura.cli seed`, idempotent). Both services are
published on `127.0.0.1` only.

To build the API image with Tesseract, set `FINURA_OCR_ENABLED=true` in `.env`
before building. Most PSX copies of results reports are scans.

### Local development

```bash
cp .env.example .env                       # set the password in all three places
docker compose up -d db                    # PostgreSQL (also creates finura_test)

cd services/api
uv sync
uv run --env-file ../../.env alembic upgrade head
uv run --env-file ../../.env python -m finura.cli seed
uv run --env-file ../../.env uvicorn finura.main:create_app --factory --reload

cd ../..
pnpm install
pnpm web:dev                               # http://localhost:3000
```

The browser only talks to the web app. The web app's server forwards
`/api/backend/*` to `FINURA_API_URL` (default `http://localhost:8000`; Docker
uses `http://api:8000`) and refuses cross-site writes.

## Configuration

All backend settings are `FINURA_*` environment variables, defined in
[config.py](services/api/src/finura/core/config.py) and documented in
[.env.example](.env.example). `.env` is git-ignored, and secrets are held as
`SecretStr`.

| Variable | Purpose |
|---|---|
| `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB` | Docker Compose database |
| `FINURA_DATABASE_URL` | Application database (`postgresql+psycopg://...`) |
| `FINURA_TEST_DATABASE_URL` | Integration-test database. Its name must end in `_test`; the suite drops and recreates its schema |
| `FINURA_DOCUMENT_STORAGE_DIR` | Where original PDFs are stored (content-addressed; absolute path) |
| `FINURA_OPERATOR_NAME` | Who API, web app, CLI `review` and CLI `reports` actions are recorded as (`api:<name>`); other CLI commands record `cli:<OS user>` |
| `FINURA_AUTO_APPROVAL_ENABLED` | Approve corroborated values after each ingestion (default `true`) |
| `FINURA_OCR_ENABLED`, `FINURA_TESSERACT_COMMAND`, `FINURA_OCR_LANGUAGE` | OCR for pages without text |
| `FINURA_MAX_UPLOAD_BYTES`, `FINURA_MAX_PDF_PAGES` | Upload limits (default 50 MiB, 600 pages) |
| `FINURA_EXTRACTION_TIMEOUT_SECONDS`, `FINURA_EXTRACTION_MEMORY_LIMIT_MB` | Limits for the isolated extraction process (default 300 s, 2048 MB) |
| `FINURA_LLM_PROVIDER` | `gemini` or `ollama` (default `ollama`) |
| `FINURA_GEMINI_API_KEY`, `FINURA_GEMINI_MODEL` | Gemini (a free key from Google AI Studio; default model `gemini-3.1-flash-lite`) |
| `FINURA_OLLAMA_BASE_URL`, `FINURA_OLLAMA_MODEL` | Local Ollama (default `qwen3:4b`). Docker Compose points it at the host |
| `FINURA_LLM_MAX_TOKENS`, `FINURA_LLM_TIMEOUT_SECONDS`, `FINURA_GEMINI_TIMEOUT_SECONDS` | Model limits; a Gemini request that sends nothing within the timeout is retried once |
| `FINURA_MARKET_DATABASE_URL`, `FINURA_MARKET_DATABASE_CA` | Optional: the owner's read-only MySQL market database over verified TLS (dividends, results announcements) |
| `FINURA_PYPSX_KEY_ID`, `FINURA_PYPSX_SECRET_KEY` | Optional: pyPSX yearly statements (a free paper-trading key is enough) |
| `FINURA_API_URL` | Web app only: where its server forwards API calls |

## Using the web app

Finura has no login. Every write and review decision made in the web app is
recorded as `api:<FINURA_OPERATOR_NAME>`.

| Page | What it does |
|---|---|
| `/` Analyst | Commands and questions (see below). The conversation is kept while you move between pages and lost on reload. `/?company=FFC` (the report's **Ask the analyst** button) starts with that company in focus |
| `/companies/{symbol}` | The company report (a warning when the latest stored close is more than 7 days old), in tabs: **Overview**, **Financials** (standard-template statements, annual or quarterly; select a value to see its source page), **Metrics** (formulas, inputs, blocked reasons; Recalculate), **Valuation** (multiples, history and peers; DCF and dividend discount with your assumptions or "Fill with market defaults"; scenarios and sensitivity), **Prices** (chart and history; Refresh prices), **Dividends** (events with quality issues, and the analysis by fiscal year), **Evidence** (documents, "Find new reports", third-party refresh, calculation fingerprints) |
| `/documents` | Registered documents with their review state (awaiting review, reviewed, not extracted, failed), filters and search; upload a PDF |
| `/documents/{id}` | Provenance, extraction jobs with live status and reconciliation checks, (re-)extract, page text viewer |
| `/review/{jobId}` | Candidate facts with evidence, issues and corroborations; approve, reject, or preview and apply a batch |

Analyst commands are parsed deterministically, and company names are resolved
exactly (an unknown name is never guessed):

| Type | Gets |
|---|---|
| `Analyze FFC` | Price, headline metrics with their periods, and what evidence is missing |
| `Price of EFERT` | The latest final close and recent history |
| `Value OGDC` | Multiples at the latest price and the latest model run |
| `help` | The list of commands |
| Anything that reads as a question | The AI analyst, about the company it names or the one discussed last |

Values that use a third-party figure are shown in italics and marked †.

## The AI analyst

`POST /companies/{symbol}/chat` and the analyst view answer questions such as
*"Is OGDC undervalued?"* or *"Intrinsic value of FFC?"*.

1. Finura reads the company brief (scope defaults to the one whose verified
   facts reach the latest period) and turns it into a fact sheet of about 3,000
   tokens. The sheet holds price, valuation multiples with the period of each,
   the intrinsic-value run (the assumptions of every case, each model's inputs,
   base, present values, terminal-value share and sensitivity), past and peer
   multiples (peers' statement scope named), metrics, key statement lines,
   dividends and caveats, with each figure labelled verified, `[3p]`
   (third-party) or `[prov]` (provisional).
2. The model gets a system prompt that limits it to those figures, periods,
   methods and limitations. It must keep reported, calculated and interpreted
   figures apart, never average models or present a sensitivity as a value,
   name the data it lacks, avoid buy, hold or sell wording, and end with a
   confidence line.
3. The answer is streamed as NDJSON (`thinking`, `answer`, then `done` or
   `error`). Finura then checks every figure in it against an index of the
   sheet's figures (what each measures, its unit, period, company, model, case
   and side of the price). The reply lists figures not in the facts, figures
   attached to another line (another metric, period, company, model, case, or
   the wrong side of the price) and figures copied from the question, with the
   model used and the full fact sheet.

The check reads the wording around each figure. It reports a mismatch only
where it recognises the words, so a clean check is not proof the answer is
right. Read answers alongside the fact sheet shown under them. Each question
stands alone: follow-ups do not see earlier answers yet.

| Provider | Speed on the development machine | Notes |
|---|---|---|
| Gemini (`gemini-3.1-flash-lite`) | About 2 to 3 seconds | Free tier; the key stays in `.env` |
| Ollama (`qwen3:4b`, `hermes3:3b`) | About 1 to 15 minutes on a CPU | Private and offline |

## Command line

Run commands from `services/api`:

```bash
alias finura='uv run --env-file ../../.env python -m finura.cli'
```

| Command | What it does |
|---|---|
| `finura seed` | Load verified reference data (companies, sectors, sources). Idempotent |
| `finura openapi` | Print the OpenAPI schema |
| `finura recover-jobs` | Mark jobs interrupted by a restart as failed |
| `finura ingest --file F --company FFC --type T --title "..." [--period-end D] [--ocr]` | Register a local PDF and extract it |
| `finura extract --document ID [--reextract] [--ocr]` | Extract a registered document (again) |
| `finura candidates --job ID [--status S]` | List a job's candidate facts |
| `finura reports discover --symbol X [--source market-database\|sarmaaya\|psx-financials] [--years 2019-2024] [--quarterly-only]` | List results reports and whether each is stored |
| `finura reports fetch` (same options) `[--ocr]` | Download, register and extract the reports not stored yet |
| `finura review preview --company X --decision D [filters]` | Preview a batch (decides nothing) |
| `finura review show\|cancel\|audit --batch ID` | Inspect, cancel or audit a batch |
| `finura review apply --batch ID --confirm-count N --note "..."` | Confirm and apply a previewed batch (all or nothing) |
| `finura review auto --company X [--apply]` | List, or approve, values that are corroborated |
| `finura observations --symbol X [--source scstrade\|stockanalysis\|pypsx] [--save]` | Third-party figures for cross-checking |
| `finura prices --symbol X [--days N] [--save]` | Daily prices from Sarmaaya |
| `finura dividends --symbol X [--save]` | Dividend history from the owner's market database |
| `finura metrics --company X --scope consolidated\|unconsolidated [--all]` | Calculate metrics (`--all` also lists blocked ones and why) |
| `finura valuation --company X --scope S` | Multiples at the latest final price |
| `finura valuation-models --company X --scope S --defaults` | DCF and dividend discount with the market defaults |
| `finura valuation-models --company X --scope S --assumptions FILE` | The same with your assumptions (JSON; rates as fractions) |

Every command's options are listed by `finura <command> --help`.

## Adding and refreshing data

After a results season, for each company:

```bash
finura reports fetch --symbol FFC --ocr                      # new reports; corroborated values are approved
finura review auto --company FFC                             # what else is corroborated now
finura observations --symbol FFC --save                      # refresh third-party figures
finura prices --symbol FFC --days 30 --save
finura dividends --symbol FFC --save
finura metrics --company FFC --scope consolidated
finura valuation --company FFC --scope consolidated
finura valuation-models --company FFC --scope consolidated --defaults
```

The web app does the same from the company page: **Find new reports** and the
third-party refresh on the Evidence tab, **Refresh prices**, **Recalculate**,
**Value at the latest price** and **Fill with market defaults**. "Find new
reports" reads only the owner's market database; fetching from Sarmaaya's
listing or PSX's financials site is CLI only.

The market defaults are dated: `DEFAULTS_VERSION` in
[defaults.py](services/api/src/finura/valuation/defaults.py). The current
version takes cost of equity as the 10-year PIB yield (12.85%) plus a 6%
premium, and growth as 8% for five years, then 5%. Update them when rates move.
Model runs go out of date with every new price, and nothing reruns them on a
schedule yet.

Manual ingestion and the review rules are covered step by step in
[docs/ingestion.md](docs/ingestion.md) and [docs/review.md](docs/review.md).

## API (v1)

All paths are under `/api/v1`. Errors share one shape:
`{"error": {"code", "message", "request_id"}}`. Every response carries an
`X-Request-ID`.

**Health and companies**

| Method | Path | Description |
|---|---|---|
| GET | `/health` | Liveness |
| GET | `/health/ready` | Readiness (database reachable); 503 otherwise |
| GET | `/companies?q=&limit=&offset=` | Search by symbol, name or alias |
| GET | `/companies/resolve?query=` | Exact resolution; partial matches come back as `candidates`, never as a guess |
| GET | `/companies/{symbol}` | Company profile with identity provenance |

**Documents, ingestion and review**

| Method | Path | Description |
|---|---|---|
| POST | `/documents` | Register a PDF (multipart) with its provenance |
| GET | `/documents?company=` | List registered documents |
| GET | `/documents/{id}` | Document provenance |
| GET | `/documents/{id}/pages/{n}` | Original page text as extracted |
| GET | `/documents/{id}/ingestion-jobs` | Every extraction of the document, newest first, with candidate counts |
| POST | `/documents/{id}/ingestion-jobs` | Start extraction (202; poll the job) |
| GET | `/ingestion-jobs/{id}` | Job status, warnings, reconciliations, candidate counts |
| GET | `/ingestion-jobs/{id}/candidates?status=&concept=` | Candidate facts with evidence, issues and corroborations |
| GET | `/candidate-facts/{id}` | One candidate with its review history |
| POST | `/candidate-facts/{id}/approve` | Approve as a verified fact (note required; warnings must be acknowledged) |
| POST | `/candidate-facts/{id}/reject` | Reject (reason required) |
| POST | `/review-batches` | Preview a batch: the exact eligible candidates (nothing is decided) |
| GET | `/review-batches/{id}` | A batch and its candidates' current state |
| POST | `/review-batches/{id}/apply` | Confirm: decide every previewed candidate, or none (note and item count required) |
| POST | `/review-batches/{id}/cancel` | Cancel a preview |
| GET | `/review-batches/{id}/audit` | One audit event per decided candidate, with evidence |
| GET | `/companies/{symbol}/reports` | Results reports announced in the owner's market database (from Feb 2026), and whether each is stored |
| POST | `/companies/{symbol}/reports/fetch` | Download, register and extract those reports not stored yet |

**Facts and statements**

| Method | Path | Description |
|---|---|---|
| GET | `/companies/{symbol}/facts` | Verified facts with provenance and verification history |
| GET | `/companies/{symbol}/statements/{statement}?scope=&frequency=&periods=` | `income_statement`, `balance_sheet` or `cash_flow` in the standard template, `annual` or `quarterly`; cells hold the verified fact or a marked third-party figure |
| GET | `/companies/{symbol}/observations?source=&concept=` | Third-party figures, kept apart from facts |
| POST | `/companies/{symbol}/observations/refresh?source=` | Fetch and store a source's figures |

**Calculations, prices, valuation and dividends**

| Method | Path | Description |
|---|---|---|
| POST | `/companies/{symbol}/calculation-runs?scope=` | Calculate every metric (201 new, 200 unchanged) |
| GET | `/companies/{symbol}/calculation-runs/latest?scope=` | The latest run and whether verified facts changed since |
| GET | `/companies/{symbol}/metric-table?scope=` | Every metric by fiscal period, from the latest run |
| GET | `/calculation-runs/{id}` | A stored run with every metric, its inputs and block reasons |
| GET | `/metric-definitions` | Every formula Finura calculates |
| GET | `/companies/{symbol}/prices?limit=` | Stored daily prices, newest first (`is_final=false` may be intraday) |
| POST | `/companies/{symbol}/prices/refresh?days=` | Fetch and store prices (final days are never overwritten) |
| POST | `/companies/{symbol}/valuation-runs?scope=` | Multiples at the latest final price (422 without a price) |
| GET | `/companies/{symbol}/valuation-runs/latest?scope=` | The latest valuation run and whether it is still current |
| GET | `/companies/{symbol}/valuation-model-runs/defaults?scope=` | The market-based default assumptions for the company, ready to run or adjust |
| POST | `/companies/{symbol}/valuation-model-runs?scope=` | DCF and dividend discount with the assumptions in the body (base case required; bear and bull optional) |
| GET | `/companies/{symbol}/valuation-model-runs/latest?scope=` | The latest model run with its assumptions, and whether it is still current |
| GET | `/companies/{symbol}/dividends` | Stored dividend events with quality issues |
| GET | `/companies/{symbol}/dividends/analysis?scope=` | Dividends per fiscal year: payout, cover, yield, consistency (restated for bonus issues; provisional) |
| POST | `/companies/{symbol}/dividends/refresh` | Read new dividends from the market database |

**Brief and analyst**

| Method | Path | Description |
|---|---|---|
| GET | `/companies/{symbol}/brief?scope=` | The company brief (read-only; calculates and fetches nothing) |
| POST | `/companies/{symbol}/chat?scope=` | The AI analyst: `{"question": ...}`, streamed as NDJSON |

After changing an API schema, regenerate the frontend types with
`./scripts/generate-api-types.sh`.

## Data sources

Each source Finura stores data from is registered with an access policy. The
report listings feed documents registered under `psx_announcements`. The
reasoning for every source, including the ones assessed and not used, is in
[docs/source-policy.md](docs/source-policy.md). Finura honours robots.txt and
never bypasses access controls.

| Source | Used for | Standing |
|---|---|---|
| Company results reports (PSX PDFs) | Verified facts | Official |
| Manual upload | Verified facts | Official, as supplied |
| Owner's market database (MySQL, read-only) | Results announcements, dividend history | Third-party |
| Sarmaaya | Daily prices; report listing | Third-party (unofficial beta API) |
| PSX financials site | Older filings | Official |
| scstrade, stockanalysis, pyPSX | Cross-checks; stand-ins where no verified fact exists (provisional) | Third-party |
| PSX Data Portal | Company identities and face values, entered by hand | Official (registered as restricted) |
| Gemini or Ollama | Writing the analyst's answers (no data comes from them) | Model provider |

tickeranalysts and psxterminal were retired on 2026-12-05 because their
figures were rounded and misleading.

## Development

### Checks

```bash
./scripts/check.sh
```

This runs Ruff (format and lint), mypy (strict), `alembic check`, pytest (unit
and integration), the shared-type drift check, `tsc`, ESLint and Vitest. It
loads the root `.env` if present.

- Integration tests need `FINURA_TEST_DATABASE_URL`, pointing at a database
  whose name ends in `_test`. Without it they are skipped, unless
  `FINURA_REQUIRE_INTEGRATION=1` is set.
- OCR tests need `tesseract` and are skipped, with a reason, without it.
- Test PDFs are generated at test time and belong to a fictional company
  (`SYNTH`). The test data is synthetic, and the AI tests use mocked models
  that are labelled as mocked.

CI ([.github/workflows/ci.yml](.github/workflows/ci.yml)) runs the same script
against PostgreSQL 16 with Tesseract installed. It has not yet been seen to
run on GitHub.

### Database migrations

```bash
cd services/api
uv run --env-file ../../.env alembic revision --autogenerate -m "describe change"
uv run --env-file ../../.env alembic upgrade head
```

Enums are stored as `VARCHAR` with `CHECK` constraints, and constraint names
are deterministic. `alembic check` must report no drift.

### Conventions

- Handlers are thin: validate, call a service, return a Pydantic schema.
  Services raise `FinuraError` subclasses, which map to safe HTTP errors.
- Money is `Decimal` end to end. Floats are rejected at the schema boundary,
  and the web app formats the API's decimal strings without float arithmetic.
- A change to a formula or rule bumps its version (`calc-`, `val-`, `model-`,
  `div-`, `brief-`, extractor, corroboration policy), so stored results stay
  attributable.
- The web app never computes financial values; it renders what the API returns.

## Backup and recovery

Application data lives in the `postgres-data` Docker volume. Original documents
live in the `document-storage` volume, or in `FINURA_DOCUMENT_STORAGE_DIR`
outside Docker. Back up both together, because facts cite documents by SHA-256.

```bash
docker compose exec -T db pg_dump -U finura -Fc finura > finura-$(date +%F).dump
docker compose exec -T db pg_restore -U finura -d finura --clean --if-exists < finura-YYYY-MM-DD.dump
```

## Known limitations

- **No authentication.** Anyone who can reach `127.0.0.1:8000` or `:3000` can
  register documents and approve facts. Don't publish these ports on a shared
  network.
- **Much of the data is still provisional.** Many statement figures are
  third-party stand-ins, and some values are blocked until more reports are
  verified. Every brief lists its caveats.
- **The intrinsic-value models are simple by design.**
  - The DCF grows the last fiscal year's free cash flow; a single unusual year
    moves it a lot.
  - The dividend discount model uses trailing EPS × a payout ratio (with the
    market defaults, the 3-year average), not the dividend actually paid.
  - Neither model adds cash-like investments.

  Read the values alongside their stated assumptions and sensitivity tables.
- **Coverage of older reports is thin.** Quarterly reports from 2019 onwards
  are fetched, but reports before 2019 and whole annual reports are not read
  well yet. Official dividends per share are not
  extracted, so the dividend analysis is third-party.
- **Background work runs in-process.** Ingestion jobs run as in-process tasks
  in one API process; Celery and Redis arrive with Phase 4.
- **The analyst has no memory and no tools yet.** Each question stands alone,
  against one fixed fact sheet.
- **No browser-level tests (Playwright) yet.**
- **PyMuPDF is not used** because of its AGPL-3.0 licence. pdfplumber and
  pypdfium2 cover extraction and rendering.

## Documentation

| Document | Covers |
|---|---|
| [Implementation plan](docs/implementation-plan.md) | Phases, dependencies and acceptance criteria |
| [Architecture](docs/architecture.md) | Components, data model, backend and frontend layout, testing |
| [Ingestion](docs/ingestion.md) | Ingesting a document by CLI, API or PSX fetch; normalization; issue codes |
| [Review](docs/review.md) | Batch review, audit trail, automatic approval by corroboration |
| [Calculations](docs/calculations.md) | Metrics, provisional values, valuation multiples and models, market defaults, dividend analysis |
| [Source policy](docs/source-policy.md) | Which sources are used, and why |
| [Progress](docs/progress.md) | What works today, phase by phase |
| [Pending work](docs/pending.md) | What is left, in order |

## Disclaimer

Finura produces research data, not investment advice. It does not place trades
and does not issue buy, hold or sell recommendations. Figures marked
third-party or provisional have not been verified against the company's own
reports.
