# Finura implementation plan

Finura turns `Analyze FFC` into an evidence-grounded fundamental analysis of a
Pakistan Stock Exchange (PSX) company. Financial data and arithmetic are
deterministic and reproducible. The LLM interprets requests, orchestrates typed
tools, and explains verified results. It is never the source of numbers.

Progress against this plan is tracked in [progress.md](progress.md). What is
left, in order, is in [pending.md](pending.md).

## Scope and direction

The owner's direction (2026-12-05, see [pending.md](pending.md)): the long-term
aim is an AI market-intelligence platform for Pakistani investors along the
lines of walltrade.markets. For now:

- Finura is a personal research tool: no accounts, billing or multi-user work.
- It covers two sectors and five companies until their figures are deeply
  validated, back-tested and highly accurate:
  - Fertilizer: FFC and EFERT.
  - Oil and gas exploration and production: OGDC, MARI and PPL.
- Coverage then widens to the KMI-30, then the KSE-100.
- PSX stocks only (no mutual funds, commodities or crypto).

Accuracy and validation come before breadth.

## Repository structure

```
finura/
  apps/web/                 Next.js 16 App Router frontend (React 19, TypeScript strict)
  services/api/             FastAPI backend, financial engine, AI analyst, Alembic migrations
    src/finura/<domain>/    one package per domain (see below)
    migrations/             Alembic revisions
    tests/{unit,integration,fixtures}
  packages/shared-types/    TypeScript API types generated from the backend OpenAPI schema
  infrastructure/docker/    API and web Dockerfiles, PostgreSQL init script (creates the test database)
  docs/                     architecture, calculations, ingestion, review, source policy, progress, pending work
  scripts/                  check.sh (every quality gate), generate-api-types.sh
  .github/workflows/ci.yml  runs scripts/check.sh
  docker-compose.yml        db + api + web
```

The frontend is a pnpm workspace (`apps/*`, `packages/*`).

Backend domain packages are created when their phase starts, so the tree never
contains empty placeholder modules: `core`, `db`, `api`, `companies`, `sources`,
`evidence`, `financials`, `research` (Phase 1); `ingestion`, `extraction`,
`normalization`, `validation` (Phase 2); `calculations`, `market`,
`observations`, `valuation`, `dividends`, `reports`, `briefs` (Phase 3 and the
multi-source validation steps beside it); `llm`, `chat` (Phase 5); `portfolio`
(Phase 8, not created). Each package is described in
[architecture.md](architecture.md#backend-layout-servicesapisrcfinura).

## Dependency choices

| Concern | Choice | Reason |
|---|---|---|
| Python tooling | uv, Python 3.12 | Fast, lockfile-based reproducible installs |
| API | FastAPI + Pydantic v2 | Typed request/response schemas, OpenAPI for TS type generation |
| Persistence | SQLAlchemy 2 (sync) + psycopg 3 + Alembic, PostgreSQL 16 | Sync sessions keep FastAPI handlers and future Celery workers on one code path; PG16 gives `NULLS NOT DISTINCT` unique constraints |
| Money | `decimal.Decimal`, unconstrained `NUMERIC` columns | Exact arithmetic. Floats are rejected at the schema boundary |
| Quality | pytest, mypy (strict), Ruff | Required by spec |
| Frontend | Next.js 16 App Router, React 19, Tailwind 4, shadcn/ui (Base UI), TanStack Query, Vitest, pnpm | Required by spec |
| Shared types | `openapi-typescript` over the FastAPI schema | One source of truth (Pydantic) for API contracts |
| Background work | Redis + Celery, added in Phase 4 | Not needed until research runs execute asynchronously. Until then ingestion jobs run as FastAPI background tasks |
| PDF/OCR | pdfplumber (MIT) with its bundled pypdfium2, plus the Tesseract CLI (optional) | Added in Phase 2. PyMuPDF from the original spec is AGPL-3.0 licensed and was not needed |
| Test PDFs | reportlab (dev only) | Synthetic reports are built at test time, so no real document is committed |
| Remote sources | httpx, through one fetcher with timeouts and bounded retries (`sources/http.py`) | Required by spec for retrieval. Also used by the LLM adapters |
| Owner's market database | PyMySQL, read-only over verified TLS | The database is MySQL (on Aiven). Used to find results announcements and for dividend history |
| LLM | Gemini (Google's API; the owner chose `gemini-3.1-flash-lite`) and Ollama (local), both behind `llm/provider.py`. `FINURA_LLM_PROVIDER` chooses. No vendor SDK | Added in Phase 5. Gemini answers in seconds; Ollama keeps everything on the machine but takes minutes on a CPU |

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
required input that does not exist, so it is never stored on a fact. The
calculation and valuation engines report it as a blocked value with
`missing_input`.

Later phases added ingestion jobs, document pages, candidate facts and their
review events, review batches, third-party observations, market prices,
dividend events, and calculation, valuation and valuation model runs. See
[architecture.md](architecture.md#data-model).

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

Today most steps exist but run separately, from the CLI, the API or the web
app. Nothing runs them end to end as a research run yet (Phase 4).

## Acceptance criteria per phase

1. **Foundation**: the monorepo, backend and frontend build. Migrations upgrade and downgrade cleanly on PostgreSQL. Schemas enforce the fact contract in Pydantic and in the database. Company resolution and the health API work. Pytest, mypy, Ruff, the frontend type-check, lint and Vitest all pass. Docker Compose starts the stack.
   - Status: **complete**. The CI workflow has not yet been seen to run on GitHub.
2. **Pipeline**: an FFC financial-statement PDF (official, permitted, versioned fixture) is stored, extracted, normalized into facts with page references and validated. Duplicate ingestion is idempotent. OCR failure and conflicting facts are handled and tested.
   - Status: **complete**, with controlled batch review and automatic approval by corroboration added since.
3. **Financial engine**: ratios, growth, cash-flow, dividend and valuation calculations are deterministic and versioned, and they block on missing or ineligible inputs. Edge cases are tested (zero denominators, negative earnings, scope and period mismatches).
   - Status: **complete** (2026-11-29). Many values are still blocked or provisional for lack of verified data (see [pending.md](pending.md)).
4. **Orchestration**: a full FFC research run executes against fixtures with persisted, resumable, cancellable states.
   - Status: **not started**. The research-run state machine exists from Phase 1.
5. **AI**: a provider-independent LLM interface and Gemini adapter, typed tools, a grounded report and follow-ups, and an unsupported-claim checker. Tests use mocked providers, which are labeled as mocked.
   - Status: **in progress** (started 2026-11-29). The interface, the Gemini and Ollama adapters, the fact sheet, the streamed analyst and the unsupported-figure checker work. Typed tools, a saved report per company and follow-ups that see earlier answers are not done.
6. **Live sources**: only adapters whose terms permit the use. Freshness checks.
   - Status: **not started** (freshness checks). Several third-party adapters were added earlier for multi-source validation, each recorded in [source-policy.md](source-policy.md).
7. **Frontend**: a chat-first workspace with progress, report tabs, charts and evidence inspection.
   - Status: **in progress** (started early, 2026-10-30). The workspace, analyst, report tabs, charts and evidence inspection work. Saved conversations, research-run progress and browser-level tests (Playwright) are not done.
8. **Generalization**: sector profiles, more companies, comparisons, watchlists and portfolio.
   - Status: **not started**. More companies wait until the five are validated, then the KMI-30 and the KSE-100 (see [Scope and direction](#scope-and-direction)).

## Known constraints found during planning

- PSX Data Portal terms (read 2026-10-29 from `dps.psx.com.pk`) permit only a single personal, non-commercial copy, prohibit caching, and prohibit dissemination of market data without a PSX licence. A PSX market-data adapter is therefore **not** permitted by default. See [source-policy.md](source-policy.md).
- Since then the owner has directed which sources Finura uses, each decision recorded in [source-policy.md](source-policy.md): results PDFs are downloaded from PSX, prices come from Sarmaaya's unofficial beta API, and announcements and dividend history from the owner's read-only market database. On 2026-12-05 the owner decided no PSX licence is needed for now and asked for it to be revisited before any commercial launch.
