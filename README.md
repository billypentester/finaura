# Finura

Finura is an evidence-grounded fundamental research assistant for companies
listed on the Pakistan Stock Exchange. The goal: type `Analyze FFC` and get a
traceable analysis built from official financial statements, deterministic
calculations, a transparent valuation and a plain-English explanation.

**Current status: Phase 3 (financial engine) is complete; Phase 4 has not
started.** You can
register a financial-statement PDF (or fetch the results reports FFC, EFERT,
OGDC, MARI and PPL file with PSX), extract its statements into candidate facts
with page-level provenance, review them into verified facts (values another
official report confirms are approved automatically), calculate metrics
from those facts, and store daily market prices and third-party dividend
history. All of it is available in the
web app: type `Analyze FFC` in the analyst view to see the price, the
calculated metrics and what evidence is still missing, with sources you can
open. Each company page has valuation multiples (P/E, price to book, EV /
EBITDA, dividend yield), discounted cash flow and dividend discount values with
your own assumptions (bear, base and bull, with sensitivity tables), and a
dividend analysis by fiscal year (payout, cover, yield, restated for bonus
issues); `Value FFC` in the analyst summarises the valuation. Any other
question (`What is FFC's outlook?`) goes to the AI analyst: Google's Gemini
(`FINURA_LLM_PROVIDER=gemini`, seconds per answer) or a local Ollama model
(private, minutes on a CPU) explains the company's brief, streamed as it
writes, with every figure it states checked against Finura's data. It does not
yet remember earlier questions. See
[docs/progress.md](docs/progress.md).

## Documentation

- [Implementation plan](docs/implementation-plan.md): phases, dependencies and acceptance criteria
- [Architecture](docs/architecture.md): components, data model and conventions
- [Ingesting a document manually](docs/ingestion.md): CLI and API walkthrough, review rules, issue codes
- [Reviewing values in batches](docs/review.md): preview, confirmation and audit trail
- [Financial calculations](docs/calculations.md): metrics from verified facts (provisional where a third-party figure stands in), rules and formulas
- [Source policy](docs/source-policy.md): which sources may be used, and why
- [Progress](docs/progress.md): what works today
- [Pending work](docs/pending.md): what is left, in order, starting with the data that still blocks Phase 3 values

## Prerequisites

| Tool | Version used |
|---|---|
| Docker with Compose and BuildKit (e.g. Docker Desktop) | Docker Desktop 28.3, Compose 5.6 |
| Python | 3.12 |
| [uv](https://docs.astral.sh/uv/) | 0.13.6 |
| Node.js | 24.13.1 (22.13 or later) |
| Tesseract (optional, OCR of scanned pages) | 5.3 |
| pnpm | 12.6.0 |

## Quick start (everything in Docker)

```bash
cp .env.example .env          # then set POSTGRES_PASSWORD (and the matching URLs)
docker compose up --build
```

- Web: http://localhost:3000. There is no sign-in (see [Using the web app](#using-the-web-app))
- API: http://localhost:8000. Interactive docs are at `/docs` outside production.

The API container applies migrations and loads verified reference data
(`python -m finura.cli seed`, idempotent) before serving.

## Local development

```bash
cp .env.example .env                       # set a password in all three places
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

## Using the web app

Finura is a single-user local tool with no login. Docker Compose publishes the
API and web app on `127.0.0.1` only. Every write and review decision is
recorded as `api:<FINURA_OPERATOR_NAME>`.

| Page | What it does |
|---|---|
| `/` Analyst | Type `Analyze FFC`, `Price of EFERT`, `Value OGDC` or `help`. Answers are built from verified facts, stored prices and deterministic calculations; values that use a third-party figure are marked provisional (†). Unknown names are never guessed. Questions (`Is OGDC undervalued?`) go to the AI analyst (Gemini or Ollama; `FINURA_LLM_PROVIDER`), which answers from the brief and flags figures Finura does not hold. The conversation lives only in the browser tab |
| `/companies/{symbol}` | Report tabs: Overview, Financials (verified facts by statement and period; select a value for its source page), Metrics (formulas, inputs, blocked reasons; Recalculate), Valuation (multiples at the latest final price; Value at the latest price; discounted cash flow and dividend discount with your assumptions, scenarios and sensitivity), Prices (chart, history; Refresh prices), Dividends (analysis by fiscal year: payout, cover, yield, consistency; third-party history with quality flags; Refresh dividends), Evidence (documents, price source, calculation fingerprint) |
| `/documents` | Registered reports; upload a PDF |
| `/documents/{id}` | Provenance, extraction jobs (live status, reconciliation checks), start or repeat extraction, page text viewer |
| `/review/{jobId}` | Candidates by status with their evidence and issues. Approve (note; warnings must be acknowledged; errors block) or reject (reason), one at a time or as a previewed batch confirmed by typing the item count |

The browser only talks to the web app. Its server forwards `/api/backend/*` to
the API at `FINURA_API_URL` (Docker: `http://api:8000`). It refuses cross-site
writes, so another website open in the same browser cannot post to Finura.

## Checks

```bash
./scripts/check.sh
```

This runs Ruff (format and lint), mypy (strict), `alembic check`, pytest (unit
and integration), the shared-type drift check, `tsc`, ESLint and Vitest.
Integration tests need `FINURA_TEST_DATABASE_URL`, which must point at a
database whose name ends in `_test`. The suite drops and recreates its schema.
Without the URL they are skipped, unless `FINURA_REQUIRE_INTEGRATION=1` is set.

After changing API schemas, regenerate the frontend types:

```bash
./scripts/generate-api-types.sh
```

Database migrations:

```bash
cd services/api
uv run --env-file ../../.env alembic revision --autogenerate -m "describe change"
uv run --env-file ../../.env alembic upgrade head
```

## API (v1)

| Method | Path | Description |
|---|---|---|
| GET | `/api/v1/health` | Liveness |
| GET | `/api/v1/health/ready` | Readiness (database reachable). Returns 503 otherwise |
| GET | `/api/v1/companies?q=&limit=&offset=` | Search by symbol, name or alias |
| GET | `/api/v1/companies/resolve?query=` | Exact resolution. Partial matches come back as `candidates`, never as a guess |
| GET | `/api/v1/companies/{symbol}` | Company profile with identity provenance |

| Method | Path | Description |
|---|---|---|
| POST | `/api/v1/documents` | Register a PDF (multipart) with its provenance |
| GET | `/api/v1/documents?company=` | List registered documents |
| GET | `/api/v1/documents/{id}` | Document provenance |
| GET | `/api/v1/documents/{id}/pages/{n}` | Original page text as extracted |
| GET | `/api/v1/documents/{id}/ingestion-jobs` | Every extraction of the document, newest first, with candidate counts |
| POST | `/api/v1/documents/{id}/ingestion-jobs` | Start extraction (202, poll the job) |
| GET | `/api/v1/ingestion-jobs/{id}` | Job status, warnings, reconciliations, candidate counts |
| GET | `/api/v1/ingestion-jobs/{id}/candidates?status=&concept=` | Candidate facts with evidence and issues |
| GET | `/api/v1/candidate-facts/{id}` | One candidate with its review history |
| POST | `/api/v1/candidate-facts/{id}/approve` | Persist as a verified fact (note required; warnings must be acknowledged) |
| POST | `/api/v1/candidate-facts/{id}/reject` | Reject (reason required) |
| GET | `/api/v1/companies/{symbol}/facts` | Verified facts with provenance |
| GET | `/api/v1/companies/{symbol}/statements/{statement}?scope=&frequency=&periods=` | A statement in the standard template: `income_statement`, `balance_sheet` or `cash_flow`; `frequency` is `annual` or `quarterly`. Cells hold the verified fact or a third-party figure marked as such |
| POST | `/api/v1/review-batches` | Preview a batch: the exact eligible candidates (nothing is decided) |
| GET | `/api/v1/review-batches/{id}` | A batch and its candidates' current state |
| POST | `/api/v1/review-batches/{id}/apply` | Confirm: decide every previewed candidate, or none (note and item count required) |
| POST | `/api/v1/review-batches/{id}/cancel` | Cancel a preview |
| GET | `/api/v1/review-batches/{id}/audit` | One audit event per decided candidate, with evidence |
| POST | `/api/v1/companies/{symbol}/calculation-runs?scope=` | Calculate every metric from verified facts in one scope, with third-party figures where none exist, marked provisional (201 new, 200 unchanged) |
| GET | `/api/v1/companies/{symbol}/calculation-runs/latest?scope=` | The latest stored run and whether verified facts changed since (calculates nothing) |
| GET | `/api/v1/companies/{symbol}/metric-table?scope=` | Every defined metric by fiscal period, from the latest stored run (calculates nothing) |
| GET | `/api/v1/calculation-runs/{id}` | A stored calculation run with every metric, its inputs and any block reasons |
| GET | `/api/v1/metric-definitions` | Every formula Finura calculates |
| GET | `/api/v1/companies/{symbol}/observations?source=&concept=` | Third-party figures (tickeranalysts, psxterminal, scstrade), kept apart from facts |
| POST | `/api/v1/companies/{symbol}/observations/refresh?source=` | Fetch and store a source's figures for the company |
| GET | `/api/v1/companies/{symbol}/prices?limit=` | Stored daily prices (Sarmaaya), newest first. `is_final=false` rows may be intraday |
| POST | `/api/v1/companies/{symbol}/prices/refresh?days=` | Fetch and store prices (final days are never overwritten) |
| POST | `/api/v1/companies/{symbol}/valuation-runs?scope=` | Value the company at its latest final price: P/E, price to book, market capitalisation, dividend yield (201 new, 200 unchanged, 422 without a price) |
| GET | `/api/v1/companies/{symbol}/valuation-runs/latest?scope=` | The latest valuation run and whether its price and inputs are still current |
| POST | `/api/v1/companies/{symbol}/valuation-model-runs?scope=` | Discounted cash flow and dividend discount with the owner's assumptions in the body (rates as strings; base case required, bear and bull optional): values per scenario and sensitivity tables (201 new, 200 unchanged, 422 invalid or without a price) |
| GET | `/api/v1/companies/{symbol}/valuation-model-runs/latest?scope=` | The latest model run with its assumptions, and whether its price and inputs are still current |
| GET | `/api/v1/companies/{symbol}/dividends` | Stored dividends (third-party, owner's market database), newest first, each with its quality issues |
| GET | `/api/v1/companies/{symbol}/dividends/analysis?scope=` | Dividends per fiscal year (matched to the year declared for, restated for bonus issues) with payout and cover against the scope's EPS, yield, and consistency; third-party, so provisional |
| POST | `/api/v1/companies/{symbol}/dividends/refresh` | Read dividends from the market database and store new ones (stored ones are never overwritten) |
| GET | `/api/v1/companies/{symbol}/brief?scope=` | The company brief: statements, latest metrics, valuation (multiples and the latest model run), dividends and their analysis, price and caveats in one fixed shape, each figure marked verified or third-party (reads only; scope defaults to the one with more verified facts) |
| POST | `/api/v1/companies/{symbol}/chat?scope=` | The AI analyst: `{"question": ...}` answered from the brief, streamed as NDJSON (reasoning, answer, then the checked answer with unsupported figures, or an error) |

Errors use one shape: `{"error": {"code", "message", "request_id"}}`.

## Configuration

All backend settings are `FINURA_*` environment variables (see `.env.example`
and `services/api/src/finura/core/config.py`). Secrets are never committed:
`.env` is git-ignored, and the database URL is held as a `SecretStr`.

The owner's market database (MySQL on Aiven: dividends, result announcements,
board meetings, insider transactions, sectors) is configured with
`FINURA_MARKET_DATABASE_URL` and `FINURA_MARKET_DATABASE_CA`. Finura connects
as a read-only user over verified TLS. See
[source-policy.md](docs/source-policy.md#owner-market-database-permitted-at-the-project-owners-direction-2026-11-14).

## Backup and recovery

Application data lives in the `postgres-data` Docker volume, and original
documents live in the `document-storage` volume (or `FINURA_DOCUMENT_STORAGE_DIR`
outside Docker). Back up both together: facts cite documents by SHA-256.

```bash
docker compose exec -T db pg_dump -U finura -Fc finura > finura-$(date +%F).dump
docker compose exec -T db pg_restore -U finura -d finura --clean --if-exists < finura-YYYY-MM-DD.dump
```

## Disclaimer

Finura is a research tool. It does not place trades and does not issue
buy, hold or sell recommendations.
