# Finura

Finura is an evidence-grounded fundamental research assistant for companies
listed on the Pakistan Stock Exchange. The goal: type `Analyze FFC` and get a
traceable analysis built from official financial statements, deterministic
calculations, a transparent valuation and a plain-English explanation.

**Current status: Phase 3 (financial engine) is in progress.** You can
register a financial-statement PDF, extract its statements into candidate facts
with page-level provenance, review them into verified facts, calculate metrics
from those facts, and store daily market prices. All of it is available in the
web app: type `Analyze FFC` in the analyst view to see the price, the
calculated metrics and what evidence is still missing, with sources you can
open. Valuation, dividend analysis and the AI analyst (written analysis and
follow-up questions) are **not built yet**. See [docs/progress.md](docs/progress.md).

## Documentation

- [Implementation plan](docs/implementation-plan.md): phases, dependencies and acceptance criteria
- [Architecture](docs/architecture.md): components, data model and conventions
- [Ingesting a document manually](docs/ingestion.md): CLI and API walkthrough, review rules, issue codes
- [Reviewing values in batches](docs/review.md): reviewer tokens, preview, confirmation and audit trail
- [Financial calculations](docs/calculations.md): metrics from verified facts, rules and formulas
- [Source policy](docs/source-policy.md): which sources may be used, and why
- [Progress](docs/progress.md): what works and what is next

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

- Web: http://localhost:3000. Sign in with an API token (see [Using the web app](#using-the-web-app))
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

1. Create a token if you do not have one, and add the printed line to `.env`,
   then restart the API (`docker compose up -d api`):
   ```bash
   cd services/api && uv run python -m finura.cli token --name you --roles ingest,review
   ```
2. Open http://localhost:3000/sign-in and paste the token. It is checked
   against the API, then kept in an httpOnly, SameSite=Strict cookie for 8
   hours. Page scripts never see it.
3. Use the app:

| Page | What it does |
|---|---|
| `/` Analyst | Type `Analyze FFC`, `Price of EFERT` or `help`. Answers are built from verified facts, stored prices and deterministic calculations. Unknown names are never guessed. The conversation lives only in the browser tab |
| `/companies/{symbol}` | Report tabs: Overview, Financials (verified facts by statement and period; select a value for its source page), Metrics (formulas, inputs, blocked reasons; Recalculate), Prices (chart, history; Refresh prices needs `ingest`), Evidence (documents, price source, calculation fingerprint) |
| `/documents` | Registered reports; upload a PDF (`ingest`) |
| `/documents/{id}` | Provenance, extraction jobs (live status, reconciliation checks), start or repeat extraction (`ingest`), page text viewer |
| `/review/{jobId}` | Candidates by status with their evidence and issues. Approve (note; warnings must be acknowledged; errors block) or reject (reason), one at a time or as a previewed batch confirmed by typing the item count (`review`) |

The browser only talks to the web app. Its server forwards `/api/backend/*` to
the API at `FINURA_API_URL` (Docker: `http://api:8000`) and adds the session's
token; the API's own role checks still decide what each token may do.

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

Ingestion and review need a bearer token (`FINURA_API_PRINCIPALS`; create one
with `python -m finura.cli token`). The `ingest` role registers documents and
starts jobs, the `review` role approves and rejects candidates, and any token
can read.

| Method | Path | Role | Description |
|---|---|---|---|
| GET | `/api/v1/me` | any | The token's principal name and roles |
| POST | `/api/v1/documents` | ingest | Register a PDF (multipart) with its provenance |
| GET | `/api/v1/documents?company=` | any | List registered documents |
| GET | `/api/v1/documents/{id}` | any | Document provenance |
| GET | `/api/v1/documents/{id}/pages/{n}` | any | Original page text as extracted |
| GET | `/api/v1/documents/{id}/ingestion-jobs` | any | Every extraction of the document, newest first, with candidate counts |
| POST | `/api/v1/documents/{id}/ingestion-jobs` | ingest | Start extraction (202, poll the job) |
| GET | `/api/v1/ingestion-jobs/{id}` | any | Job status, warnings, reconciliations, candidate counts |
| GET | `/api/v1/ingestion-jobs/{id}/candidates?status=&concept=` | any | Candidate facts with evidence and issues |
| GET | `/api/v1/candidate-facts/{id}` | any | One candidate with its review history |
| POST | `/api/v1/candidate-facts/{id}/approve` | review | Persist as a verified fact (note required; warnings must be acknowledged) |
| POST | `/api/v1/candidate-facts/{id}/reject` | review | Reject (reason required) |
| GET | `/api/v1/companies/{symbol}/facts` | any | Verified facts with provenance |
| POST | `/api/v1/review-batches` | review | Preview a batch: the exact eligible candidates (nothing is decided) |
| GET | `/api/v1/review-batches/{id}` | review | A batch and its candidates' current state |
| POST | `/api/v1/review-batches/{id}/apply` | review | Confirm: decide every previewed candidate, or none (note and item count required) |
| POST | `/api/v1/review-batches/{id}/cancel` | review | Cancel a preview |
| GET | `/api/v1/review-batches/{id}/audit` | review | One audit event per decided candidate, with evidence |
| POST | `/api/v1/companies/{symbol}/calculation-runs?scope=` | any | Calculate every metric from verified facts in one scope (201 new, 200 unchanged) |
| GET | `/api/v1/companies/{symbol}/calculation-runs/latest?scope=` | any | The latest stored run and whether verified facts changed since (calculates nothing) |
| GET | `/api/v1/calculation-runs/{id}` | any | A stored calculation run with every metric, its inputs and any block reasons |
| GET | `/api/v1/metric-definitions` | public | Every formula Finura calculates |
| GET | `/api/v1/companies/{symbol}/observations?source=&concept=` | any | Third-party figures (tickeranalysts, psxterminal), kept apart from facts |
| POST | `/api/v1/companies/{symbol}/observations/refresh?source=` | ingest | Fetch and store a source's figures for the company |
| GET | `/api/v1/companies/{symbol}/prices?limit=` | any | Stored daily prices (Sarmaaya), newest first. `is_final=false` rows may be intraday |
| POST | `/api/v1/companies/{symbol}/prices/refresh?days=` | ingest | Fetch and store prices (final days are never overwritten) |

Errors use one shape: `{"error": {"code", "message", "request_id"}}`.

## Configuration

All backend settings are `FINURA_*` environment variables (see `.env.example`
and `services/api/src/finura/core/config.py`). Secrets are never committed:
`.env` is git-ignored, and the database URL is held as a `SecretStr`.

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
