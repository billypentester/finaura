# Finura implementation plan

Finura turns `Analyze FFC` into an evidence-grounded fundamental analysis of a
Pakistan Stock Exchange (PSX) company. Financial data and arithmetic are
deterministic and reproducible. The LLM interprets requests, orchestrates typed
tools, and explains verified results. It is never the source of numbers.

Progress against this plan is tracked in [progress.md](progress.md).

## Repository structure

```
finura/
  apps/web/                 Next.js App Router frontend (TypeScript strict)
  services/api/             FastAPI backend, financial engine, Alembic migrations
    src/finura/<domain>/    one package per domain (see below)
    migrations/             Alembic revisions
    tests/{unit,integration}
  packages/shared-types/    TypeScript API types generated from the backend OpenAPI schema
  infrastructure/docker/    Dockerfiles
  docs/                     architecture, data model, source policy, progress
  scripts/                  developer and CI scripts
  docker-compose.yml        postgres + api + web
```

Backend domain packages are created when their phase starts, so the tree never
contains empty placeholder modules: `core`, `db`, `api`, `companies`, `sources`,
`evidence`, `financials`, `research` (Phase 1); `ingestion`, `extraction`,
`normalization`, `validation` (Phase 2); `calculations`, `analysis`, `valuation`
(Phase 3); `llm`, `reports`, `chat` (Phase 5); `portfolio` (Phase 8).

## Dependency choices

| Concern | Choice | Reason |
|---|---|---|
| Python tooling | uv, Python 3.12 | Fast, lockfile-based reproducible installs |
| API | FastAPI + Pydantic v2 | Typed request/response schemas, OpenAPI for TS type generation |
| Persistence | SQLAlchemy 2 (sync) + psycopg 3 + Alembic, PostgreSQL 16 | Sync sessions keep FastAPI handlers and future Celery workers on one code path; PG16 gives `NULLS NOT DISTINCT` unique constraints |
| Money | `decimal.Decimal`, unconstrained `NUMERIC` columns | Exact arithmetic. Floats are rejected at the schema boundary |
| Quality | pytest, mypy (strict), Ruff | Required by spec |
| Frontend | Next.js App Router, React, Tailwind, shadcn/ui, TanStack Query, Vitest | Required by spec |
| Shared types | `openapi-typescript` over the FastAPI schema | One source of truth (Pydantic) for API contracts |
| Background work | Redis + Celery, added in Phase 4 | Not needed until research runs execute asynchronously |
| PDF/OCR | pdfplumber (MIT) with its bundled pypdfium2, plus the Tesseract CLI (optional) | Added in Phase 2. PyMuPDF from the original spec is AGPL-3.0 licensed and was not needed |

## Data model (Phase 1 core)

- `sectors`: PSX sector classification (`FERTILIZER`, ...).
- `companies` and `company_aliases`: verified symbol registry with identity provenance (source URL and verification timestamp).
- `sources`: the source registry. Each source records provider, category, access method, terms URL, access policy (`permitted`, `restricted`, `prohibited`, `under_review`), restrictions and attribution.
- `source_documents`: stored original documents (SHA-256 content hash, unique for idempotent ingestion), origin (`retrieved`, `uploaded`, `fixture`), publication date, reporting period and evidence status.
- `financial_facts`: one reported value with full provenance: concept, original label/value/scale, normalized `NUMERIC` value, currency, unit, period start/end/type, statement type and scope, source document, page/table reference, extraction method, validation status, restatement link and transformation metadata. DB `CHECK` constraints enforce the period, currency and scale invariants, and a uniqueness constraint prevents duplicate facts per document.
- `fact_verification_events`: append-only verification history for every status change.
- `research_runs`: workflow state (`queued`, `running`, `completed`, `completed_with_warnings`, `blocked`, `failed`, `cancelled`) with an idempotency key, attempts, safe error details and warnings. Transitions are enforced by a state machine in the service layer.

Evidence states: `verified`, `provisional`, `conflicted`, `stale` and `rejected`
apply to stored facts and documents. `missing` is a data-quality outcome for a
required input that does not exist, so it is reported by the validation layer
(Phase 2) rather than stored on a fact.

## Research workflow (target, Phases 2 to 5)

```
resolve company → plan required evidence → find missing/stale evidence
→ retrieve (permitted sources) or use uploaded/fixture documents
→ extract → normalize → validate/reconcile → calculate eligible metrics
→ sector analysis → valuation (only where inputs qualify)
→ grounded report → unsupported-claim check → persist run → chat follow-ups
```

Every step reads and writes the database, so a run can resume after failure
or a `blocked` state. Blocked inputs block only the dependent calculations. The
run can still finish as `completed_with_warnings` with documented gaps.

## Acceptance criteria per phase

1. **Foundation**: the monorepo, backend and frontend build. Migrations upgrade and downgrade cleanly on PostgreSQL. Schemas enforce the fact contract in Pydantic and in the database. Company resolution and the health API work. Pytest, mypy, Ruff, the frontend type-check, lint and Vitest all pass. Docker Compose starts the stack.
2. **Pipeline**: an FFC financial-statement PDF (official, permitted, versioned fixture) is stored, extracted, normalized into facts with page references and validated. Duplicate ingestion is idempotent. OCR failure and conflicting facts are handled and tested.
3. **Financial engine**: ratios, growth, cash-flow, dividend and valuation calculations are deterministic and versioned, and they block on missing or ineligible inputs. Edge cases are tested (zero denominators, negative earnings, scope and period mismatches).
4. **Orchestration**: a full FFC research run executes against fixtures with persisted, resumable, cancellable states.
5. **AI**: a provider-independent LLM interface and Gemini adapter, typed tools, a grounded report and follow-ups, and an unsupported-claim checker. Tests use mocked providers, which are labeled as mocked.
6. **Live sources**: only adapters whose terms permit the use. Freshness checks.
7. **Frontend**: a chat-first workspace with progress, report tabs, charts and evidence inspection.
8. **Generalization**: sector profiles, more companies, comparisons, watchlists and portfolio.

## Known constraints found during planning

- PSX Data Portal terms (read 2026-10-29 from `dps.psx.com.pk`) permit only a single personal, non-commercial copy, prohibit caching, and prohibit dissemination of market data without a PSX licence. A PSX market-data adapter is therefore **not** permitted by default. See [source-policy.md](source-policy.md).
