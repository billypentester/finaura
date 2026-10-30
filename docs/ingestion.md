# Ingesting a financial statement manually

This guide covers registering an original PDF (for example an FFC quarterly
report you have downloaded yourself), extracting its statements, and reviewing
the extracted values until they become verified financial facts.

```
Register document → Extract → Normalize → Validate → Review → Persist approved facts
```

Nothing extracted is trusted automatically. Every value is a **candidate**
until a reviewer approves it, and only approval creates a row in
`financial_facts`.

## Before you start

1. **Check that you may use the document.** Finura does not download documents
   for you. Only register files you obtained legitimately and may use for this
   purpose. Record any restrictions in `usage_restrictions`. PSX Data Portal
   content cannot be registered (see [source-policy.md](source-policy.md)).
2. **Configure storage.** Set `FINURA_DOCUMENT_STORAGE_DIR` in `.env` to an
   absolute path, for example `/home/you/finaura/storage/documents`.
   Original files are stored there under their SHA-256 and never modified.
3. **Optional: OCR.** Digitally generated PDFs never need OCR. For scanned
   pages, install `tesseract` and set `FINURA_OCR_ENABLED=true`, or pass
   `--ocr` to the CLI.

## Where to put a file for testing

Put downloaded reports in **`storage/inbox/`** at the repository root, for
example:

```
storage/inbox/FFC-2025-Q3-condensed-interim-financial-statements.pdf
```

`storage/` is git-ignored, so real company documents are never committed. The
inbox is only a convenient place to keep originals. Registration copies the
file into the content-addressed store, and the copy in the inbox can be
deleted afterwards. Do **not** put real reports under `services/api/tests/`:
test fixtures are synthetic by policy.

## Option A: the CLI (no API token needed)

Run from `services/api`:

```bash
uv run --env-file ../../.env python -m finura.cli ingest \
  --file ../../storage/inbox/FFC-2025-Q3-condensed-interim-financial-statements.pdf \
  --company FFC \
  --type quarterly_report \
  --title "FFC condensed interim financial statements, nine months to 30 Sep 2025" \
  --period-end 2025-09-30 \
  --usage "Downloaded by me from the company website for personal research"
```

Omit any option you do not know. `--published` and `--source-url` are also
available, and unknown metadata is stored as unknown. The command prints the
document and job ids, the candidate counts by status, the warnings and the
reconciliation results.

List what was extracted:

```bash
uv run --env-file ../../.env python -m finura.cli candidates --job <job-id>
uv run --env-file ../../.env python -m finura.cli candidates --job <job-id> --status blocked
```

The CLI is an operator tool with direct database access. Its actions are
recorded as `cli:<os user>`. Approvals and rejections go through the API
(Option B, steps 5 and 6).

## Option B: the HTTP API

Create a token once and put the printed `FINURA_API_PRINCIPALS='[...]'` line
in `.env` (keep the single quotes), then restart the API:

```bash
uv run --env-file ../../.env python -m finura.cli token --name bilal --roles ingest,review
```

Roles: `ingest` registers documents and starts jobs. `review` approves and
rejects candidates. Any valid token can read.

```bash
TOKEN=...   # printed once by the command above
API=http://localhost:8000/api/v1

# 1. Register (multipart upload; unknown fields may be omitted)
curl -s -H "Authorization: Bearer $TOKEN" \
  -F file=@storage/inbox/FFC-2025-Q3.pdf \
  -F company_symbol=FFC -F document_type=quarterly_report \
  -F title="FFC Q3 2025 condensed interim financial statements" \
  -F reporting_period_end=2025-09-30 \
  -F usage_restrictions="personal research only" \
  $API/documents

# 2. Start extraction (returns 202 with a queued job)
curl -s -X POST -H "Authorization: Bearer $TOKEN" $API/documents/<document-id>/ingestion-jobs

# 3. Poll the job: queued → running → succeeded | succeeded_with_warnings | failed
curl -s -H "Authorization: Bearer $TOKEN" $API/ingestion-jobs/<job-id>

# 4. Review candidates (filter by status or concept), with the page text as evidence
curl -s -H "Authorization: Bearer $TOKEN" "$API/ingestion-jobs/<job-id>/candidates?status=pending_review"
curl -s -H "Authorization: Bearer $TOKEN" $API/documents/<document-id>/pages/5

# 5. Approve (a note is required; warnings must be acknowledged explicitly)
curl -s -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"note": "checked against page 5", "acknowledge_warnings": false}' \
  $API/candidate-facts/<candidate-id>/approve

# 6. Or reject (a reason is required)
curl -s -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"reason": "value belongs to the prior-year column"}' \
  $API/candidate-facts/<candidate-id>/reject

# 7. Approved facts
curl -s -H "Authorization: Bearer $TOKEN" "$API/companies/FFC/facts?concept=revenue"
```

## What gets extracted

- **Primary statements only**: financial position, profit or loss,
  comprehensive income and cash flows. The statement of changes in equity and
  the notes are stored as page text but not parsed into values (a warning
  says so).
- A page counts as a statement only if a line is a statement **heading**
  (for example "Condensed Interim Unconsolidated Statement of Profit or
  Loss"). Mentions inside sentences and table-of-contents entries don't count.
- Columns are rebuilt from word positions. Each value keeps its page, the
  printed row label, the note reference, the full printed line and the
  column heading it sat under.

## How values are normalized

| Aspect | Rule |
|---|---|
| Concept | Exact match of the printed label against `normalization/taxonomy.py`, within the statement type. No fuzzy matching. Unlisted labels stay unmapped. |
| Sign | `(1,234)` is −1,234. Labels whose wording carries the sign ("Net cash used in…", "Net decrease in…") are not mapped, because the printed number is positive. |
| Nil | `-` is read as 0 with a `nil_value` warning. |
| Scale and currency | From the table's unit line ("Rupees in thousand" gives PKR × 1,000). Per-share rows need their own unit on the row ("(Rupees)") and are never multiplied by the table's scale. |
| Period | From the column heading. Duration columns must state their length ("Quarter ended", "Nine months ended", "Year ended") and an end date. Quarter = 3 months, half year and nine months = `year_to_date`, year = `annual`. Balance-sheet columns are instants. Opening and closing cash balances become instants. |
| Scope | From the heading: "unconsolidated" (also "standalone" or "separate") or "consolidated". If a heading states no scope **and** the same document labels other statements "consolidated" (FFC's interim reports do this), the unlabelled statements are read as unconsolidated with a `scope_inferred` warning the reviewer must acknowledge. Without labelled consolidated statements nothing is assumed. |
| Sign rules | Labels whose wording states a direction ("Net cash used in…", "Net decrease in…") and always-outflow items (dividends paid, capital expenditure, taxes and finance cost paid) must be printed negative. Otherwise `sign_ambiguous` blocks the value. Signs are never flipped. |
| Layout | Fragments printed with no gap are one token, so "9" + "5,293,909" is 95,293,909. Side-by-side balance sheets (liabilities left, assets right) are split into panels. Labels wrapped onto a lowercase continuation line are joined. Underline dashes outside any column, and a stray `=` between figures, are ignored. Each row records its panel and the section heading it sits under ("NON - CURRENT LIABILITIES"). |
| Unlabelled totals | A balance-sheet figure printed without a label is named only when arithmetic proves it: it equals the sum of the rows directly above it in the same panel and column (nested totals first replace their rows; rounding of one unit per figure is tolerated), and "Total" + its section heading is a section total in the taxonomy (total equity, non-current and current assets, non-current and current liabilities, total liabilities). Side totals are never inferred. The candidate's label reads `[no label] total under '<heading>'` and carries a `subtotal_inferred` warning. A figure that does not add up stays unmapped. |

Every step is recorded in the candidate's `transformation` list.

## Issues and statuses

A candidate is `blocked` if it has any **error**. It can then only be
rejected. Otherwise it is `pending_review`. **Warnings** must be acknowledged
(`acknowledge_warnings: true`) to approve.

| Code | Severity | Meaning |
|---|---|---|
| `unmapped_label` | error | Label not in the taxonomy (or carries its own sign) |
| `missing_unit` | error | No currency/scale declaration applies |
| `ambiguous_period` | error | Column heading lacks a period length or date, or has several |
| `ambiguous_scope` | error | Heading does not say consolidated or unconsolidated |
| `invalid_number` | error | Value is not a well-formed number |
| `missing_page_reference` | error | Value not tied to a page |
| `company_identity_unconfirmed` | error | The company's registered name was not found in the document |
| `period_after_document_period` | error | Period ends after the document's stated reporting period |
| `duplicate_in_document` | error | Same item, period and value read twice in the document |
| `conflicting_values` | error | Another document, the same document or an approved fact reports a different value for the same item and period |
| `reconciliation_failed` | error | Balance sheet or cash movement does not reconcile. A warning for gross profit and for total equity and liabilities = equity + liabilities sections, which an item printed between equity and liabilities can break |
| `fact_contract_violation` | error | Fails the financial-fact contract (for example period length) |
| `sign_ambiguous` | error | Outflow/decrease label but the value is printed without parentheses |
| `already_approved` | error | A re-extraction found an item already approved from this document |
| `nil_value` | warning | A dash was read as 0 |
| `scope_inferred` | warning | Unlabelled statement read as unconsolidated (see Scope above) |
| `subtotal_inferred` | warning | A figure printed without a label was named a section total by arithmetic (see Unlabelled totals above). Check the total on the page |
| `ocr_value` | warning | Read by OCR. Compare with the page image |
| `fiscal_year_mismatch` | warning | Cumulative period does not start at the company's fiscal year start |

Conflicts are re-evaluated whenever evidence changes. Rejecting the wrong
one of two conflicting values unblocks the other, and that re-evaluation is
recorded as a `revalidated` review event.

## Audit trail

For reviewing many values at once, see [review.md](review.md) (batch review).

- `candidate_review_events`: every approval, rejection, re-validation and supersession, with actor, note and status change. Decisions also record the `batch_id` (if any) and an `evidence` snapshot of the source.
- `fact_verification_events`: the created fact's history (`provisional`, then `verified`, with the reviewer's note).
- `document_pages`: the original text of every page, as read by each job.
- `ingestion_jobs`: warnings, reconciliation results, and failure code and message.

## Failure behavior

- Unreadable, encrypted or empty PDFs are refused at registration. Nothing is stored.
- Re-registering identical bytes returns `409 duplicate_document` with the existing id.
- Parsing runs in a separate process with a timeout (`FINURA_EXTRACTION_TIMEOUT_SECONDS`) and a memory limit (`FINURA_EXTRACTION_MEMORY_LIMIT_MB`).
- If storing results fails, the job is marked `failed` and none of its pages or candidates are kept. A failed job can be retried with a new job.
- **Re-extraction** (after an extractor or taxonomy fix): `POST /documents/{id}/ingestion-jobs?reextract=true`, or `python -m finura.cli extract --document <id> --reextract [--ocr]`. When the new job's results are stored, the earlier jobs' undecided candidates become `superseded`, with an audit event, in the same transaction. Approved facts are never touched. A new candidate that repeats an approved fact from the same document is blocked with `already_approved`. If re-extraction fails, nothing changes.
- Jobs interrupted by a restart are marked `failed` (`interrupted`) by `python -m finura.cli recover-jobs`, which the Docker image runs at startup.

## Results on real FFC reports (2026-10-30)

Three FFC condensed interim reports supplied by the user were ingested:
Q1 2026 (a digital PDF, with a scanned cover letter), and H1 2026 and 9M 2026
(both fully scanned and read by OCR, mean confidence 0.92–0.96).

| Report | Candidates | Ready for review | Blocked | Reconciliations passed |
|---|---|---|---|---|
| Q1 2026 (text) | 313 | 188 | 125 (all unmapped labels) | 12 / 12 |
| H1 2026 (OCR) | 399 | 201 | 198 | 14 / 15 |
| 9M 2026 (OCR) | 395 | 214 | 181 | 14 / 14 |

Cross-checks:
- **The audited 31 Dec 2025 balance sheet** reprinted in all three reports: 29 items were read identically from the text layer and both OCR scans, with no disagreements. Nine items are missing from one report because OCR garbled their labels ("Deferred tax fiability"), so they stayed unmapped instead of being guessed.
- **Unconsolidated quarterly revenue and profit after tax** from the three reports add up exactly to the 9M cumulative figures.

Problems the real reports exposed, now fixed with tests:
- Split leading digits (95,293,909 read as "9" and "5,293,909")
- Spaced negatives `( 66,166,432)`
- Two-panel balance sheets
- "Three month period ended" wording
- Period length given only in the subtitle
- Unlabelled standalone statements
- OCR year headings merging across columns
- `(Rupees 000)` mistaken for a data row
- Underline dashes
- "September30," with no space

**Extractor 0.3.0 (2026-10-30): unlabelled totals.** The three reports were
extracted again (the 40 approved facts were kept). Total equity is now a
candidate at 31 Dec 2025, 31 Mar 2026 and 30 Jun 2026 (both scopes) and at
30 Sep 2026 (unconsolidated). It is still missing for 30 Sep 2026
consolidated: OCR lost the "General reserves" figure and split
"177,495,527" into two tokens, so nothing adds up and nothing is named.

- Consolidated equity (FFC Q1: 276,000,052 at 31 Mar 2026) excludes "Share in
  revaluation reserve of associates" (366,742), which FFC prints between equity
  and liabilities. The equity-and-liabilities check fails by exactly that
  amount, as a warning on the totals involved.
- In the 9M report FFC prints that reserve inside equity: its 31 Dec 2025
  consolidated equity is 264,804,952 against 264,438,210 in Q1. If both were
  approved they would be flagged as conflicting values.

Remaining blocks are deliberate:
- Unmapped labels. Most are company-specific lines, unlabelled subtotals or OCR-garbled labels.
- One H1 column headed "2026S" by OCR, so its period is unknown.
- Two consolidated "Dividend paid" values that OCR read without parentheses (`sign_ambiguous`).
- One consolidated prior-year cash reconciliation, because the exchange-rate line for that column was not read.

## Known limitations

- Layout reconstruction has been tested on synthetic PDFs and on these three
  FFC reports. Other companies' layouts may expose new gaps.
- Unlabelled totals are named only on balance sheets, and only section
  totals. Unlabelled subtotals within a section (FFC's revenue reserves) stay
  unmapped. OCR errors in a component stop the total from being named.
- No reviewer override: a reviewer cannot correct a concept, period or unit.
  An imperfect candidate can only be rejected. Fix the extractor or taxonomy,
  then re-extract.
- Batch review exists ([review.md](review.md)), but each value should still be checked against the page before its batch is confirmed.
- Only PKR is recognized. Restatements are not modeled yet. A restated
  comparative shows up as `conflicting_values`.
