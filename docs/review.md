# Reviewing extracted values in batches

Extracted values are **candidates**. A candidate becomes a verified financial
fact through an explicit reviewer decision, or through the
[corroboration policy](#automatic-approval-by-corroboration) when another
official document, an exact cross-report sum or an exact full-precision
third-party figure confirms it. Batch review lets one reviewer make that
decision for a filtered set of candidates. It takes two steps:

```
preview (nothing changes)  →  apply (explicit confirmation, all or nothing)
```

Single-candidate review (`POST /candidate-facts/{id}/approve|reject`, see
[ingestion.md](ingestion.md)) is unchanged and remains available.

## Safeguards

| Safeguard | How it is enforced |
|---|---|
| Batches never apply themselves | A batch is only created by a reviewer's preview and only applied by the same reviewer's confirmation. (Automatic approval is a separate, narrower path: [see below](#automatic-approval-by-corroboration)) |
| Default approval batches are clean | Only `pending_review` candidates (no errors) with **no warnings**. Blocked, warning-bearing, approved, rejected and superseded candidates are excluded. Filters only narrow this set. A preview with nothing eligible is refused (`empty_batch`) |
| Warnings need explicit acceptance | `--acknowledge-warning CODE` (API: `acknowledge_warnings`) adds candidates whose only warnings are the named codes. It is approval-only and recorded on the batch |
| Reviewer identity | Finura has no login. Decisions are recorded as `api:<FINURA_OPERATOR_NAME>`, from the web app, the API and the CLI alike. Only the actor who previewed a batch can apply or cancel it |
| Exact preview | The batch stores the exact candidate ids and a fingerprint of each one's state (status, issues, value, period, scope, source). Size is capped (`FINURA_REVIEW_BATCH_MAX_ITEMS`, default 200): a preview that matches more is refused, so narrow the filters |
| Explicit confirmation | Apply requires the previewed item count (`--confirm-count`) and a non-empty note |
| Stale previews | Previews expire (`FINURA_REVIEW_BATCH_TTL_MINUTES`, default 30); applying an expired one is refused with `stale_batch`. On apply, every candidate is locked and re-fingerprinted. Any change (decided elsewhere, a new conflict, a re-extraction) refuses the whole batch with `stale_batch` |
| Duplicate submissions | An applied or cancelled batch refuses further applies (`batch_closed`) |
| All or nothing | Every item goes through the normal approval or rejection path inside one database transaction. One failure rolls everything back, and the batch stays `previewed` |
| Approved decisions are final | Approved, rejected and superseded candidates are never eligible. Nothing is reset or reversed |
| Audit per fact | One `candidate_review_events` row per candidate with reviewer, time, decision, note, `batch_id` and an evidence snapshot (document id, title and SHA-256, page, table, printed line and value, normalized value, period, scope, resulting fact id). Approved facts also get a `fact_verification_events` entry naming the batch |

## 1. Who decisions are recorded as

Set `FINURA_OPERATOR_NAME` in `.env` (for example `bilal`). Every preview,
approval and rejection is recorded as `api:<name>`. There is no token or
login. Restart the API container (`docker compose up -d api`) after changing it.

## 2. Preview a batch

```bash
uv run --env-file ../../.env python -m finura.cli review preview \
  --company FFC --decision approve \
  --document <document-id> --statement financial_position --period-end 2026-03-31
```

`--company` and `--decision approve|reject` are required. Filters:
`--document <document-id>`, `--statement` (`financial_position`,
`profit_or_loss`, `comprehensive_income`, `cash_flows`, `changes_in_equity`,
`notes`, `other_disclosure`), `--scope consolidated|unconsolidated`,
`--period-type instant|quarter|year_to_date|annual`, `--period-end YYYY-MM-DD`,
`--concept`, and `--acknowledge-warning CODE` (repeatable, approval only).

The preview prints every candidate (page, concept, scope, period, printed
value, normalized value), the batch id, the item count and the expiry, plus
the exact apply command. **Nothing is decided by a preview.** Check each value
against the page before confirming. The page text is at
`GET /documents/{id}/pages/{n}`, or open the PDF itself.

## 3. Confirm (or cancel)

```bash
uv run --env-file ../../.env python -m finura.cli review apply \
  --batch <batch-id> --confirm-count <item count from the preview> \
  --note "Checked against page 5 of the Q1 2026 report"

uv run --env-file ../../.env python -m finura.cli review cancel --batch <batch-id>
```

A rejection batch works the same way with `--decision reject`. It may include
blocked candidates, and the note is recorded as the rejection reason.

## 4. Inspect the audit trail

```bash
uv run --env-file ../../.env python -m finura.cli review show  --batch <batch-id>
uv run --env-file ../../.env python -m finura.cli review audit --batch <batch-id>
```

The API equivalents:

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/v1/review-batches` | Preview: `{"company_symbol", "decision", "filters": {...}, "acknowledge_warnings": []}`. Filter keys: `document_id`, `statement_type`, `statement_scope`, `period_type`, `period_end`, `concept` |
| GET | `/api/v1/review-batches/{id}` | The batch and its candidates' current state |
| POST | `/api/v1/review-batches/{id}/apply` | `{"note", "confirm_item_count"}` |
| POST | `/api/v1/review-batches/{id}/cancel` | Cancel a preview |
| GET | `/api/v1/review-batches/{id}/audit` | One event per decided candidate, with evidence |
| GET | `/api/v1/candidate-facts/{id}` | A candidate's full review history (`batch_id`, `evidence`) |
| GET | `/api/v1/companies/{symbol}/facts` | Verified facts |

## Automatic approval by corroboration

The owner approved this on 2026-10-30, for new documents and for the
existing backlog. On 2026-11-15 the owner allowed an exact full-precision
vendor figure to corroborate (`corroboration-v2`) and accepted two inferences
for named companies (`corroboration-v3`); on 2026-11-29 the standalone inference
for FFC too (`corroboration-v4`); on 2026-12-05 the single-set inference for
OGDC and MARI and the borrowed unit for every company (`corroboration-v5`).
The policy is `corroboration-v5`
(`services/api/src/finura/ingestion/auto_approval.py`); audit rows keep the
name of the version that approved them. It approves a pending
candidate only when **all** of these hold:

| # | Rule | Detail |
|---|---|---|
| 1 | No errors | Blocked candidates are never approved |
| 2 | Only accepted warnings | Accepted for every company: `ocr_value`, `nil_value` and (v5) `unit_inferred`: a unit borrowed from the document's other statements is confirmed by the exact match rule 4 requires, since a wrong scale would be a thousandfold off. Accepted by the owner for named companies (`OWNER_ACCEPTED_WARNINGS`, 2026-11-15): `scope_inferred` for EFERT, OGDC, MARI and (2026-11-29) FFC (an unlabelled statement in a document with labelled consolidated ones is the standalone one), `currency_inferred` for EFERT (its "Amounts in thousand" are PKR) and (2026-12-05) `scope_single_set` for OGDC and MARI (a report that labels no statement consolidated presents the company's own). Any other warning (`subtotal_inferred`, `reconciliation_failed`, `fiscal_year_mismatch`, PPL's `scope_inferred`, ...) needs a person. The approval note names any owner-accepted warning it relied on |
| 3 | Its statement reconciles | Every reconciliation check the candidate's job ran on the same statement and scope passed, for every period of that statement. A statement with no applicable check doesn't fail this rule; rule 4 still applies |
| 4 | Something corroborates it | **Same value:** another document's pending candidate, or a verified fact, states the same concept, period, scope and value. **Cross-report arithmetic:** an exact flow equation with a term from another document, a period + the period after it = both combined (Q1 + Q2 = H1, H1 + Q3 = 9M). Amounts only, not per-share figures. **Full-precision source (v2):** a third-party figure equal to the value exactly, from a source known to report the candidate's scope (stated, or evident from at least 3 agreeing values), rounded no more coarsely than the printed figure. Three sources qualify: scstrade (amounts in PKR thousands, per-share figures to two decimals) and, since 2026-12-05, stockanalysis.com (whole rupees, S&P Global data; consolidated) and pyPSX (PKR thousands; standalone, yearly). So scstrade and pyPSX can corroborate amounts printed in thousands, and stockanalysis amounts printed in thousands or in rupees. Only items found equal to the companies' statements are mapped from each |
| 5 | Nothing disagrees | No other document (any undecided candidate) or non-rejected fact states a different value, no cross-report equation fails, and no third-party figure differs beyond both figures' precision |

Agreement with a vendor that rounds never corroborates: the market database,
and until their retirement on 2026-12-05 tickeranalysts (millions) and
psxterminal (two decimals of a billion). A full-precision match shows only
that the value was read correctly: it settles no warning, so a warning the
policy has not accepted for the company (`subtotal_inferred`, PPL's
`scope_inferred`, ...) still needs a person. Any vendor disagreement, from any
source, sends the value to a person.

**Versions.** Each owner decision that changed the rules made a new version:

| Version | Date | What changed |
|---|---|---|
| `corroboration-v1` | 2026-10-30 (approved), 2026-11-14 (first run) | Rules 1 to 5 with document corroboration only: the same value in another document or a verified fact, or an exact cross-report sum. Accepted warnings `ocr_value` and `nil_value` |
| `corroboration-v2` | 2026-11-15 | An exact full-precision third-party figure in a known scope corroborates (rule 4). Rounded vendors still never do |
| `corroboration-v3` | 2026-11-15 | `OWNER_ACCEPTED_WARNINGS`: `scope_inferred` for EFERT, OGDC and MARI, and `currency_inferred` for EFERT |
| `corroboration-v4` | 2026-11-29 | `scope_inferred` for FFC too |
| `corroboration-v5` | 2026-12-05 | `unit_inferred` accepted for every company (`ALLOWED_WARNINGS`), and `scope_single_set` for OGDC and MARI, both new warnings of extractor 0.5.0 (see [ingestion.md](ingestion.md)). Rules 1, 3, 4 and 5 are unchanged from v4. On the same day stockanalysis and pyPSX were added as full-precision sources under the unchanged rule 4, and tickeranalysts and psxterminal were retired |

**How it approves:** through the same single-candidate path as a reviewer
(`review.approve_candidate`), so the fact, its `fact_verification_events` and
the `candidate_review_events` row with its evidence snapshot are written
exactly as for a manual approval. The actor is `policy:corroboration-v5`. The
note names the policy, who ran it, and every corroboration (document and page,
or the equation with each term's source). A rule change means a new policy
version, so audit rows always say which rules approved a value.

**When it runs:**

- After every successful ingestion job, over the company's whole pending
  backlog, because a new report can corroborate older values as well as its
  own. Recorded as run by `system:ingestion`. If the policy fails, the job
  still succeeds and every candidate stays pending (the failure is logged).
  Turn it off with `FINURA_AUTO_APPROVAL_ENABLED=false`.
- On demand from the CLI, recorded as run by `api:<FINURA_OPERATOR_NAME>`
  (the approvals' actor is still the policy). Without `--apply` nothing
  changes; the output ends with the pending, approvable and left-for-a-person
  counts and the reasons:

```bash
cd services/api
# Lists what would be approved, each with its corroboration, and why the rest wasn't
uv run --env-file ../../.env python -m finura.cli review auto --company FFC
# Approves exactly those values, in one transaction (all or nothing)
uv run --env-file ../../.env python -m finura.cli review auto --company FFC --apply
```

Running it again approves nothing new unless new evidence arrived.

**In the web app:** each pending candidate on the review page has an
"Automatic approval" section: the corroborations found and the reasons the
policy left it for a person. A fact's provenance panel shows who verified it
(`policy:corroboration-v5`, an earlier version, or `api:<operator>`) and the
full approval note.
The API returns the same as `auto_approval` on candidates and
`verification_history` on facts.

### First run of v4 (2026-11-29)

After the owner accepted the standalone inference for FFC, v4 approved **115
FFC standalone values**, exactly the ones that were corroborated and held only
by `scope_inferred`. FFC now has 348 verified facts (233 consolidated, 115
standalone). 295 FFC candidates are still left for a person: no corroboration
(272), other warnings (28), statement not reconciled (18), a vendor disagrees (12).

### First run of v3 (2026-11-15)

After the owner accepted the standalone inference for EFERT, OGDC and MARI and
EFERT's PKR currency, v3 approved **395 values**: EFERT 254 (118 consolidated,
136 standalone), OGDC 89 and MARI 52 (standalone). 259 of them are corroborated
by another report only (the same value, or an exact cross-report sum), 81 by
scstrade only, and 55 by both. A second run approves nothing more. Verified
facts for the three companies went from 82 to 477. FFC and PPL are unchanged.

### First run of v2 (2026-11-15)

scstrade figures were stored for all five companies (1,080 values), then v2
ran on every backlog:

- **Approved: 29.** FFC 5 consolidated (cash and total assets at 30 Jun 2026,
  cash at 30 Sep 2026, EPS for Q3 2025 and Q2 2026) and PPL 24 standalone
  (FY2025 revenue and tax, balance-sheet totals at 31 Dec 2025, 31 Mar and
  30 Sep 2026, and quarterly profit or loss).
- **Corroborated by scstrade but left for a person: 227**, all held by a
  warning: `scope_inferred` (EFERT 78, OGDC 74, MARI 34), `currency_inferred`
  (EFERT 78), `subtotal_inferred` (75 across the five), plus 8 vendor
  disagreements and 8 failing cross-report sums.
- **scstrade disagrees with 12 pending values and 3 verified facts.** The
  pending ones (FFC 2, EFERT 5, PPL 5) are mostly OCR misreads in candidates:
  EFERT total assets 2024 162,022,131 against 162,922,131; EFERT profit before
  tax 2024 read as 746; PPL gross profit FY2025 451,797,970 against
  151,797,970; the PPL Dec 2025 line split. The verified FFC facts differ
  because of the total equity definition (the 366,742 revaluation reserve) and
  one scstrade error: FFC's Q3 2026 profit before tax of 5,168,238 thousand,
  below its own profit after tax.

### First run on the FFC backlog (2026-11-14)

Previewed, then applied: **122 of 537** pending candidates approved, all
consolidated. A second run approved nothing.

| Statement | Approved | Corroboration |
|---|---|---|
| Balance sheet | 34 | Same value (31 Dec 2025 comparatives in the H1 and 9M reports, and the Q1 facts) |
| Profit or loss | 86 | Cross-report arithmetic (Q1 + Q2 = H1, H1 + Q3 = 9M; every equation held exactly) |
| Cash flows | 2 | Same value (opening cash) |

Left for a person: 415. Reasons (a candidate can have several):

| Reason | Candidates |
|---|---|
| Warnings a person must check (`scope_inferred` 313, `subtotal_inferred` 28) | 322 |
| No other document confirms the value | 281 |
| Statement does not reconcile (H1 consolidated cash flows: the 2025 cash movement check fails by 386,887 thousand) | 18 |
| A vendor differs (tickeranalysts' quarterly profit before tax and tax differ by PKR 7 to 20 million, probably the levies grouping; EPS Q2 2025 14.28 vs 13.83) | 10 |

Verified FFC facts went from 106 to 228, and the FFC consolidated metric run
from 38 to 93 computed values.

## First real review: FFC Q1 2026 balance sheet

These are the candidates with **no warnings** in the Q1 2026 report
(document `275a6535-d4bc-441b-8fe1-d0fcb733e197`, pages 3 and 7). As of
2026-10-30 they are the 40 consolidated balance-sheet values: 20 at 31 Mar
2026 and 20 at 31 Dec 2025. The standalone values all carry the
`scope_inferred` warning, so the default batch excludes them.

Start with the 20 current-period values:

```bash
cd services/api

uv run --env-file ../../.env python -m finura.cli review preview \
  --company FFC --decision approve \
  --document 275a6535-d4bc-441b-8fe1-d0fcb733e197 \
  --statement financial_position --scope consolidated --period-end 2026-03-31

# Compare every row with page 7 of storage/inbox/FFC/FFC_30_March.pdf, then:
uv run --env-file ../../.env python -m finura.cli review apply \
  --batch <batch-id printed by the preview> --confirm-count 20 \
  --note "Q1 2026 consolidated balance sheet at 31 Mar 2026 checked against page 7"

uv run --env-file ../../.env python -m finura.cli review audit --batch <batch-id>
```

Then repeat with `--period-end 2025-12-31` for the comparative column. If the
preview shows a different count from the one above, something changed since
this was written; review what the preview shows.

The standalone statements (page 3) need an explicit decision on the inferred
scope. Preview them with `--scope unconsolidated --acknowledge-warning
scope_inferred` only if you accept that the unlabelled statements are FFC's
standalone ones.
