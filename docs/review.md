# Reviewing extracted values in batches

Extracted values are **candidates**. A candidate becomes a verified financial
fact only through an explicit reviewer decision. Batch review lets one
reviewer make that decision for a filtered set of candidates. It takes two
steps:

```
preview (nothing changes)  →  apply (explicit confirmation, all or nothing)
```

Single-candidate review (`POST /candidate-facts/{id}/approve|reject`, see
[ingestion.md](ingestion.md)) is unchanged and remains available.

## Safeguards

| Safeguard | How it is enforced |
|---|---|
| Nothing is approved automatically | A batch is only created by a reviewer's preview and only applied by the same reviewer's confirmation |
| Default approval batches are clean | Only `pending_review` candidates (no errors) with **no warnings**. Blocked, warning-bearing, approved, rejected and superseded candidates are excluded. Filters only narrow this set |
| Warnings need explicit acceptance | `--acknowledge-warning CODE` (API: `acknowledge_warnings`) adds candidates whose only warnings are the named codes. It is approval-only and recorded on the batch |
| Reviewer identity | A token with the `review` role. The previewing reviewer is the only one who can apply or cancel |
| Exact preview | The batch stores the exact candidate ids and a fingerprint of each one's state (status, issues, value, period, scope, source). Size is capped (`FINURA_REVIEW_BATCH_MAX_ITEMS`, default 200) |
| Explicit confirmation | Apply requires the previewed item count (`--confirm-count`) and a note |
| Stale previews | Previews expire (`FINURA_REVIEW_BATCH_TTL_MINUTES`, default 30). On apply, every candidate is locked and re-fingerprinted. Any change (decided elsewhere, a new conflict, a re-extraction) refuses the whole batch with `stale_batch` |
| Duplicate submissions | An applied or cancelled batch refuses further applies (`batch_closed`) |
| All or nothing | Every item goes through the normal approval or rejection path inside one database transaction. One failure rolls everything back, and the batch stays `previewed` |
| Approved decisions are final | Approved, rejected and superseded candidates are never eligible. Nothing is reset or reversed |
| Audit per fact | One `candidate_review_events` row per candidate with reviewer, time, decision, note, `batch_id` and an evidence snapshot (document id, title and SHA-256, page, table, printed line and value, normalized value, period, scope, resulting fact id). Approved facts also get a `fact_verification_events` entry naming the batch |

## 1. Create a reviewer token (once)

From `services/api`:

```bash
uv run --env-file ../../.env python -m finura.cli token --name bilal --roles review
```

The token is printed **once**. Store it in your password manager. The command
also prints the exact line for `.env`. Replace the existing
`FINURA_API_PRINCIPALS=...` line with it:

```
FINURA_API_PRINCIPALS='[{"name":"bilal","token_sha256":"<printed hash>","roles":["review"]}]'
```

Keep the single quotes: without them the `.env` readers strip the inner
double quotes and the setting fails to parse. Only the SHA-256 hash goes into
`.env`. Restart the API container
(`docker compose up -d api`) if you will use the HTTP API.

The CLI reads the token from `FINURA_REVIEW_TOKEN`. If that is unset and you
are at a terminal, it asks with a hidden prompt. The token is never printed
or logged. Don't put the token itself in `.env` or your shell history. Either
type it at the prompt, or export it in the current shell only:

```bash
read -rs FINURA_REVIEW_TOKEN && export FINURA_REVIEW_TOKEN
```

## 2. Preview a batch

```bash
uv run --env-file ../../.env python -m finura.cli review preview \
  --company FFC --decision approve \
  --document <document-id> --statement financial_position --period-end 2026-03-31
```

Filters: `--document`, `--statement`, `--scope`, `--period-type`,
`--period-end`, `--concept`, and `--acknowledge-warning CODE` (repeatable,
approval only).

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
| POST | `/api/v1/review-batches` | Preview: `{"company_symbol", "decision", "filters": {...}, "acknowledge_warnings": []}` |
| GET | `/api/v1/review-batches/{id}` | The batch and its candidates' current state |
| POST | `/api/v1/review-batches/{id}/apply` | `{"note", "confirm_item_count"}` |
| POST | `/api/v1/review-batches/{id}/cancel` | Cancel a preview |
| GET | `/api/v1/review-batches/{id}/audit` | One event per decided candidate, with evidence |
| GET | `/api/v1/candidate-facts/{id}` | A candidate's full review history (`batch_id`, `evidence`) |
| GET | `/api/v1/companies/{symbol}/facts` | Verified facts |

All batch endpoints require the `review` role.

## First real review: FFC Q1 2026 balance sheet

These are the candidates with **no warnings** in the Q1 2026 report
(document `275a6535-d4bc-441b-8fe1-d0fcb733e197`, pages 3 and 7). As of
2026-10-30 they are the 40 consolidated balance-sheet values: 20 at 31 Mar
2026 and 20 at 31 Dec 2025. The standalone values all carry the
`scope_inferred` warning, so the default batch excludes them.

Start with the 20 current-period values:

```bash
cd services/api
read -rs FINURA_REVIEW_TOKEN && export FINURA_REVIEW_TOKEN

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
