# Pending work

Last updated: 2026-11-14. What is done is in [progress.md](progress.md); this
file lists what is left, in the recommended order. Each item says what it
needs, what it unlocks and when it counts as done.

| # | Item | Depends on | Unlocks |
|---|---|---|---|
| 1 | [Step 2: automatic approval by corroboration](#1-step-2-automatic-approval-by-corroboration) | — | More verified facts, fewer blocked metrics |
| 2 | [Step 3: reports for all five companies](#2-step-3-reports-for-all-five-companies) | Step 2 (so new reports don't add to the manual backlog) | EFERT, OGDC, MARI, PPL facts; new FFC quarters |
| 3 | [Step 4: dividends and third-party fallback in metrics](#3-step-4-dividends-and-third-party-fallback-in-metrics) | Market database adapter | 3c dividend analysis, fewer blocked metrics |
| 4 | [3b: valuation](#4-3b-valuation) | Verified earnings and book value (steps 2 and 3) | Fair value ranges in the report and analyst |
| 5 | [3c: dividend analysis](#5-3c-dividend-analysis) | Step 4 | Yield, payout and coverage history |
| 6 | [Review backlog decisions](#6-review-backlog-decisions-owner) | Owner | Standalone statements, the last balance-sheet gaps |
| 7 | [Phases 4 to 8](#7-phases-4-to-8) | Phase 3 | Research runs, AI analyst, more companies |
| 8 | [Engineering loose ends](#8-engineering-loose-ends) | — | Confidence that the app keeps working |

## 1. Step 2: automatic approval by corroboration

**Goal:** values that another official source confirms become verified facts
without a manual review. The owner approved this for new documents and for the
existing backlog (2026-10-30).

**Backlog today:** 537 FFC candidates are `pending_review` (Q1 report 102, H1
212, 9M 223). Every one carries at least one warning: `ocr_value` 435,
`scope_inferred` 313, `subtotal_inferred` 28.

### Rules

A pending candidate is approved automatically only when **all** of these hold:

1. **No errors.** Blocked candidates are never eligible.
2. **Only allowlisted warnings.** These are accepted automatically:
   - `ocr_value`
   - `nil_value`

   These still need a person:
   - `scope_inferred`
   - `subtotal_inferred`
   - `reconciliation_failed`
3. **Its statement reconciles.** Every reconciliation check of the job that covers the candidate passes.
4. **At least one independent corroboration** from another official document:
   - **Same value:** another report states the same concept, period, scope and
     value, or the value already exists as a verified fact. Example: a
     31 Dec 2025 balance sheet figure repeated as a comparative in the H1 and
     9M reports.
   - **Cross-report arithmetic:** flows add up exactly across reports. For
     example, Q1 (Q1 report) + Q2 three months (H1 report) = H1 six months
     (H1 report), and the same for 9M. This is what unlocks profit or loss,
     where each report covers different periods.
5. **Nothing disagrees.** The candidate is excluded if any of these differ from it:
   - another document
   - a verified fact
   - a third-party observation, beyond both figures' precision

**What doesn't count:** agreement with vendors (psxterminal, tickeranalysts,
the market database) never corroborates on its own. Vendors round to millions
and disagree with each other. A vendor disagreement still blocks automatic
approval and sends the candidate to manual review.

### How it fits the existing code

- Approve through the existing single-candidate path
  (`ingestion/review.approve_candidate`), as batch review does, so facts,
  `fact_verification_events` and `candidate_review_events` are written the
  same way.
- **Audit actor:** `policy:corroboration-v1`.
- **Approval note:** names the corroborating evidence (document, page and
  value, or the equation).
- **Evidence snapshot:** stored as for a batch.
- **When it runs:**
  - after every successful ingestion job, for new documents
  - from a command for the backlog: `finura.cli review auto --company FFC`
    shows what would be approved, and `--apply` approves it
- **Versioning:** changing a rule creates a new policy version
  (`corroboration-v2`), so audit rows always say which rules approved a value.
- **Web app:** facts approved by the policy show their actor and corroboration
  in the provenance panel. The review page shows why each remaining candidate
  wasn't approved automatically.

### Expected effect (estimated on 2026-11-14)

| Today's backlog | Approvable by rule |
|---|---|
| Consolidated balance sheet | about 34 values (same value) |
| Consolidated cash flows | about 3 values (same value) |
| Consolidated profit or loss | 0 by same value; most of the 100 once cross-report arithmetic is in |
| Standalone (unconsolidated) statements | 0 while `scope_inferred` needs a person; 65 values are already corroborated (see [item 6](#6-review-backlog-decisions-owner)) |

### Done when

- Rules are implemented and unit-tested: every rule, both corroboration kinds, and disagreements from documents, facts and vendors.
- Integration tests on PostgreSQL cover idempotency (a second run approves nothing new), all-or-nothing per run, and the audit rows.
- The backlog is previewed and then applied, with counts recorded in [progress.md](progress.md).
- FFC metrics are recalculated with the new facts.

## 2. Step 3: reports for all five companies

**Goal:** Finura finds and ingests the quarterly and annual reports of FFC,
EFERT, OGDC, MARI and PPL itself, instead of waiting for uploads.

- **Where the links come from:** the owner's market database
  (`corporate_announcements` → `result_announcements` +
  `corporate_announcement_attachments`). It has result announcements since
  Feb 2026, each with links to the PSX PDFs on `dps.psx.com.pk`.
- **Older reports:** annual reports for history come from company investor
  relations pages or PSX.
- **Code needed:**
  - **Market database adapter:** read-only, SQLAlchemy plus a MySQL driver
    such as PyMySQL. Uses `FINURA_MARKET_DATABASE_URL` and
    `FINURA_MARKET_DATABASE_CA` with verified TLS.
  - **Docker:** the API container needs the CA file mounted, since
    `storage/certs/` is not in the image.
  - **Retrieval:** download the PDF, register it with its source URL and
    announcement date, and ingest it. Downloads are deduplicated by SHA-256,
    which already exists, so re-running is safe.
  - **Commands:**
    - `finura.cli reports discover --symbol X` lists announcements and whether each PDF is already stored.
    - `finura.cli reports fetch --symbol X` downloads and ingests the new ones.
  - **Web app:** a "Find new reports" action on the company page.
- **Extractor work expected:**
  - The extractor was tuned on FFC's layouts.
  - EFERT, OGDC, MARI and PPL will have different headings and line items.
  - The exploration and production companies have a June fiscal year and
    sector-specific lines (exploration costs, royalties).
  - Expect taxonomy additions and new layout fixes. Bump `EXTRACTOR_VERSION`
    each time.
- **Policy:** the PSX terms restrict automated use. The owner accepted this
  (see [source-policy.md](source-policy.md)).
- **Done when:** each of the five companies has its 2026 reports ingested,
  reconciliations pass or are explained, and step 2 has run on them.

## 3. Step 4: dividends and third-party fallback in metrics

**Dividends**
- Import `dividend_events` from the market database as external
  observations: ex-date, face value, payout %, dividend per share. They are
  third-party, so they are labelled as such and never verified facts.
- **Data quality first:** the earliest ex-date for each of the five companies
  is exactly 2015-01-01, which looks like a placeholder. Exclude or flag such
  rows. Cross-check DPS against payout % × face value.
- **Official DPS later:** extract it from the directors' report and the
  notes, which the extractor doesn't read yet. When an official value exists,
  it replaces the third-party one.

**Third-party fallback in metrics**
- The statement tables already show a vendor figure, marked, where no
  verified fact exists. The metric engine doesn't use fallbacks yet.
- Where an input has no verified fact, a metric may use a third-party figure.
  The result is then labelled **provisional, third-party** and lists the
  vendor input.
- Verified and provisional values are never mixed silently.
- Bump `CALCULATION_VERSION`.

**Done when:** dividend history shows on the company page with its source.
Metrics that were blocked only by missing inputs show provisional values,
clearly marked, and become verified once the facts exist.

## 4. 3b: valuation

**Covers:**
- Multiples: P/E, P/B, dividend yield and EV/EBITDA, where inputs exist.
- Discounted cash flow.
- Dividend discount model.
- Bear, base and bull scenarios.
- Sensitivity tables.

**Inputs:**
- **Price:** the latest **final** price from `market_prices`.
- **Earnings and book value:** from verified facts, or provisional
  third-party ones (step 4), labelled.
- **Assumptions:** discount rate, growth and payout are stored with each run.

**Rules:**
- Deterministic and versioned.
- Blocks when inputs are missing.
- No buy, hold or sell wording (see the README disclaimer).

**Done when:** FFC has a stored valuation run with every input traced to a
fact, price or assumption, shown on the company page and in the analyst.

## 5. 3c: dividend analysis

**Covers:**
- Dividend per share history.
- Yield on the latest final price.
- Payout ratio and cover against verified EPS.
- Consistency over years.

**Needs:** step 4 dividends, and annual EPS from verified facts.

## 6. Review backlog decisions (owner)

These need a person because the right answer is a judgement:

- **`scope_inferred` (313 candidates):**
  - The unlabelled statements in FFC's reports are taken to be the standalone
    (unconsolidated) ones.
  - If you accept that inference once per document, step 2 can treat the
    warning as acknowledged for that document.
  - That unlocks the 65 standalone values that are already corroborated.
- **`subtotal_inferred` (28):** section totals named by arithmetic. Approve in
  the review page after checking the page.
- **Total equity at 30 Sep 2026 (consolidated):** OCR damage on the scanned 9M
  report left no candidate. Enter it manually from the page, or re-scan.
- **FFC equity definition:**
  - The Q1 report excludes the 366,742 "share in revaluation reserve of
    associates" from total equity; the 9M report includes it.
  - So the Dec 2025 total equity differs between the two reports and will
    show as a conflict.
  - Decide which definition Finura uses.
- **505 blocked candidates:** mostly rows with errors (unmapped labels,
  impossible values). Reject in bulk once step 2 is in, or leave them; they
  never become facts.

## 7. Phases 4 to 8

From [implementation-plan.md](implementation-plan.md):

- **4. Orchestration:**
  - Research runs that execute end to end for a company.
  - Persisted, resumable and cancellable states.
  - Celery and Redis replace in-process background tasks.
- **5. AI:**
  - A provider-independent LLM interface.
  - A grounded report and follow-up answers.
  - A checker for unsupported claims.
  - The analyst chat (`components/analyst/`) is where it answers. Today that
    chat is deterministic only.
- **6. Live sources:** freshness checks, and only adapters whose use is
  decided.
- **7. Frontend, the rest:**
  - Saved conversations.
  - Research-run progress.
  - Browser-level tests (Playwright).
- **8. Generalization:**
  - Sector profiles.
  - More companies.
  - Comparisons.
  - Watchlists and portfolio.

## 8. Engineering loose ends

- **CI:** `.github/workflows/ci.yml` has never been seen to run on GitHub.
  Push, then confirm it passes.
- **Browser tests:** none yet. The web app is covered by unit tests and manual
  checks only.
- **tickeranalysts observations:** never stored, because the site couldn't be
  reached from the development sandbox. Refresh them from the company page's
  Evidence tab.
- **Docker image builds** on this machine sometimes fail on DNS lookups in
  Docker Desktop. Retry `docker compose up -d --build api web`.

### Owner actions outside Finura

- Consider rotating the Aiven `avnadmin` password. It was shared in a chat
  session, and the funds app's `.env` must be updated if you do. Finura uses
  its own `finura_ro` user and is unaffected.
- The funds app's database URL has `useSSL=false`, and the server accepts
  unencrypted connections. Consider requiring TLS there, using the same CA
  file.
