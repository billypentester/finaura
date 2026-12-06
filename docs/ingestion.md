# Ingesting a financial statement manually

This guide covers registering an original PDF (for example an FFC quarterly
report you have downloaded yourself), extracting its statements, and reviewing
the extracted values until they become verified financial facts.

```
Register document → Extract → Normalize → Validate → Review → Persist approved facts
```

Nothing extracted is trusted on its own. Every value is a **candidate**
until it is approved, and only approval creates a row in `financial_facts`.
A reviewer approves values, or the automatic-approval policy does when other
evidence corroborates them exactly: another official document, cross-report
arithmetic, or a full-precision third-party figure. The current policy and
its rules are in
[review.md](review.md#automatic-approval-by-corroboration).

## Before you start

1. **Check that you may use the document.** Finura does not download documents
   for you in this flow (Option C fetches results reports from PSX). Only
   register files you obtained legitimately and may use for this purpose.
   Record any restrictions in `usage_restrictions`. A document can only be
   registered under a source whose policy is `permitted`, so PSX Data Portal
   content cannot be registered (see [source-policy.md](source-policy.md)).
2. **Configure storage.** Set `FINURA_DOCUMENT_STORAGE_DIR` in `.env` to an
   absolute path, for example `/home/you/finaura/storage/documents`.
   Original files are stored there under their SHA-256 and never modified.
3. **Optional: OCR.** Digitally generated PDFs never need OCR. Only pages with
   almost no text layer (fewer than 20 characters) are read by OCR. For
   scanned pages, install `tesseract` and set `FINURA_OCR_ENABLED=true`, or
   pass `--ocr` to the CLI. `FINURA_TESSERACT_COMMAND` (default `tesseract`)
   and `FINURA_OCR_LANGUAGE` (default `eng`) choose the program and language.
   Pages are rendered at 300 dpi.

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

## Option A: the CLI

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

`--file`, `--company`, `--type` and `--title` are required. `--type` is one of
`annual_report`, `half_year_report`, `quarterly_report`,
`financial_results_announcement`, `corporate_announcement`,
`market_data_snapshot`, `macro_publication` or `other`. Omit any other option
you do not know. `--published` and `--source-url` are also available, and
unknown metadata is stored as unknown. The document is registered under the
`manual_upload` source. The command prints the document and job ids, the
candidate counts by status, the warnings and the reconciliation results.

List what was extracted:

```bash
uv run --env-file ../../.env python -m finura.cli candidates --job <job-id>
uv run --env-file ../../.env python -m finura.cli candidates --job <job-id> --status blocked
```

The CLI is an operator tool with direct database access. Its actions are
recorded as `cli:<os user>`. Approvals and rejections go through the API
(Option B, steps 5 and 6) or a batch review ([review.md](review.md)).

## Option B: the HTTP API

There is no authentication. Writes are recorded as `api:<FINURA_OPERATOR_NAME>`.

```bash
API=http://localhost:8000/api/v1

# 1. Register (multipart upload; unknown fields may be omitted)
curl -s \
  -F file=@storage/inbox/FFC-2025-Q3.pdf \
  -F company_symbol=FFC -F document_type=quarterly_report \
  -F title="FFC Q3 2025 condensed interim financial statements" \
  -F reporting_period_end=2025-09-30 \
  -F usage_restrictions="personal research only" \
  $API/documents

# 2. Start extraction (returns 202 with a queued job)
curl -s -X POST $API/documents/<document-id>/ingestion-jobs

# 3. Poll the job: queued → running → succeeded | succeeded_with_warnings | failed
curl -s $API/ingestion-jobs/<job-id>

# 4. Review candidates (filter by status or concept), with the page text as evidence
curl -s "$API/ingestion-jobs/<job-id>/candidates?status=pending_review"
curl -s $API/documents/<document-id>/pages/5

# 5. Approve (a note is required; warnings must be acknowledged explicitly)
curl -s -H "Content-Type: application/json" \
  -d '{"note": "checked against page 5", "acknowledge_warnings": false}' \
  $API/candidate-facts/<candidate-id>/approve

# 6. Or reject (a reason is required)
curl -s -H "Content-Type: application/json" \
  -d '{"reason": "value belongs to the prior-year column"}' \
  $API/candidate-facts/<candidate-id>/reject

# 7. Approved facts
curl -s "$API/companies/FFC/facts?concept=revenue"
```

- Registration also takes `source_code` (default `manual_upload`), `source_url`
  and `publication_date`. A source whose policy is not `permitted` is refused
  with 403.
- `GET /documents?company=FFC` lists registered documents. Each document
  (in the list, `GET /documents/<document-id>` and the registration response)
  carries `latest_extraction`: its newest job's status and candidate counts by
  status, or `null` if it was never extracted (two queries for any number of
  documents). A document's `evidence_status` is set at registration and does
  not follow review; use `latest_extraction` to see what still waits for a
  reviewer.
  `GET /documents/<document-id>/ingestion-jobs` lists every extraction of a
  document, newest first. `GET /candidate-facts/<candidate-id>` returns one
  candidate with its review history.
- A page is read from the latest successful job unless `?job_id=` names another.
- A job ends `succeeded_with_warnings` when it has any job-level warning (for
  example pages read by OCR or not read at all, a statement type that is not
  parsed, the company name not found, or no values found).

## Option C: fetch reports announced on PSX

Finura can find and fetch the financial-results PDFs FFC, EFERT, OGDC, MARI
and PPL file with PSX. The PDFs always come from `dps.psx.com.pk`. Where the
list of reports comes from depends on `--source`:

| `--source` | Lists | Needs |
|---|---|---|
| `market-database` (default) | Results announcements from Feb 2026 (title, date, period, PDF link) | `FINURA_MARKET_DATABASE_URL` and `FINURA_MARKET_DATABASE_CA` in `.env` |
| `sarmaaya` | Sarmaaya's report listing: quarterly and annual reports, from 2025 | `--years` |
| `psx-financials` | PSX's financials site (`FINURA_PSX_FINANCIALS_BASE_URL`, default `https://financials.psx.com.pk`): annual and quarterly filings back to 2013 | `--years` |

See [source-policy.md](source-policy.md#psx_announcements-permitted-at-the-project-owners-direction-2026-11-14)
for each source.

```bash
cd services/api
# Lists every results announcement with a PDF, and the document already holding it
uv run --env-file ../../.env python -m finura.cli reports discover --symbol EFERT
# Downloads, registers and extracts the ones not stored yet; most PSX copies are scans
uv run --env-file ../../.env python -m finura.cli reports fetch --symbol EFERT --ocr
# The same from Sarmaaya's report listing, which also lists annual reports and
# earlier quarters (years are the years the periods end in)
uv run --env-file ../../.env python -m finura.cli reports fetch --symbol EFERT --source sarmaaya --years 2025-2026 --ocr
# Older filings from PSX's financials site (whole annual reports left out)
uv run --env-file ../../.env python -m finura.cli reports fetch --symbol EFERT --source psx-financials --years 2019-2024 --quarterly-only --ocr
```

- `--years` is one year (`2025`) or a range (`2019-2024`). It is required with
  `--source sarmaaya` and `--source psx-financials`, and not used with the
  market database. `--quarterly-only` applies to `psx-financials` only: annual
  filings there are whole annual reports, which the extractor does not read
  well yet. Half years are listed as quarterly filings.
- A report counts as stored when a document with the same link, or the same
  company and period end, is registered. The owner's uploads of FFC's reports
  are therefore not fetched again: the PSX copy is the same evidence.
- Each report is registered on its own (`retrieved`, type
  `financial_results_announcement`, source `psx_announcements`, with its PSX
  link, announcement date and period end), so one failure does not stop the
  others. Identical bytes under another link are reported as `duplicate`.
  Each report ends `registered`, `duplicate` or `failed`; the command exits
  with 1 if any failed.
- PDFs are only downloaded from `https://dps.psx.com.pk/download/document/`
  (`FINURA_PSX_DOCUMENTS_URL_PREFIX`), whatever link the listing holds. The
  same size and page limits apply as for uploads (see Failure behavior).
- Reports fetched by the CLI are recorded as `api:<FINURA_OPERATOR_NAME>`, the
  same actor as the API, not `cli:<os user>`.
- The automatic-approval policy ([review.md](review.md#automatic-approval-by-corroboration))
  runs after each extraction.
- In the web app: company page, Evidence tab, "Find new reports". It and the
  API (`GET /companies/{symbol}/reports`, `POST /companies/{symbol}/reports/fetch`)
  read the owner's market database only; use the CLI for the other listings.
  The API container reads scans only when built and run with
  `FINURA_OCR_ENABLED=true`.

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
- **Concepts:** `normalization/taxonomy.py` defines 71 concepts, each with the
  exact labels that map to it:
  - profit or loss (24): revenue, cost of sales, gross profit, operating
    expenses and the oil and gas lines (royalty, exploration expenditure,
    transportation charges), finance costs, share of profit of associates,
    levies, profit before and after tax, earnings per share;
  - comprehensive income (2): profit after tax and total comprehensive income;
  - financial position (31): the section totals, share capital and reserves,
    property, plant and equipment, the oil and gas assets and provisions,
    inventories, receivables, cash, payables, borrowings, leases, deferred
    tax, investments and non-controlling interest;
  - cash flows (15): operating, investing and financing totals, net change in
    cash with opening and closing balances, exchange-rate effect, cash
    generated from operations, taxes, finance costs and dividends paid,
    capital expenditure, disposal proceeds, interest and dividends received.

## How values are normalized

| Aspect | Rule |
|---|---|
| Concept | Exact match of the printed label against `normalization/taxonomy.py`, within the statement type. No fuzzy matching. Unlisted labels stay unmapped. |
| Sign | `(1,234)` is −1,234. Labels whose wording carries the sign ("Net cash used in…", "Net decrease in…") are not mapped, because the printed number is positive. |
| Nil | `-` is read as 0 with a `nil_value` warning. |
| Scale and currency | From the table's unit line ("Rupees in thousand" gives PKR × 1,000), also when it is drawn inside a dash rule ("----(Rupees '000)----"). A unit line that states only a scale ("Amounts in thousand", as in EFERT's reports) is read in the company's reporting currency with a `currency_inferred` warning. Per-share rows need their own unit on the row ("(Rupees)") and are never multiplied by the table's scale. When a statement's unit line cannot be read (OGDC's 2019 balance sheet prints "(Rupees '000)" but its text layer leaves it out) and every other statement in the document declares the same unit, that unit is used with a `unit_inferred` warning (extractor 0.5.0, 2026-12-05). If the other statements disagree, nothing is assumed. |
| Period | From the column heading. Duration columns must state their length ("Quarter ended", "Nine months ended", "Year ended") and an end date ("September 30, 2026", "30 September 2026", or day-first numeric "30.09.2026" and "30-09-2026"). The day of a printed date is never a value, so "AS AT 30 SEPTEMBER 2026" stays a heading. A column headed only by a year ("2026", common in annual results) takes its month and day from the statement's title or "As at …" line, only when that states exactly one date (recorded as a `period_date_from_title` step). Quarter = 3 months, half year and nine months = `year_to_date`, year = `annual`. Balance-sheet columns are instants. Opening and closing cash balances become instants. |
| Scope | From the heading: "unconsolidated" (also "standalone" or "separate") or "consolidated". If a heading states no scope **and** the same document labels other statements "consolidated" (FFC's interim reports do this), the unlabelled statements are read as unconsolidated with a `scope_inferred` warning the reviewer must acknowledge. If the document labels **no** statement consolidated, it presents one set, the company's own (OGDC's and MARI's 2019 to 2024 quarterlies, from before they had subsidiaries to consolidate): read as unconsolidated with a `scope_single_set` warning (extractor 0.5.0, 2026-12-05). A heading with contradictory scope words is never assumed. |
| Sign rules | Labels whose wording states a direction ("Net cash used in…", "Net decrease in…") and always-outflow items (dividends paid, capital expenditure, taxes and finance cost paid) must be printed negative. Otherwise `sign_ambiguous` blocks the value. Signs are never flipped. |
| Layout | Fragments printed with no gap are one token, so "9" + "5,293,909" is 95,293,909. Side-by-side balance sheets (liabilities left, assets right) are split into panels. Labels wrapped onto a lowercase continuation line are joined. Underline dashes outside any column, and a stray `=` between figures, are ignored. Note references are recognised under every "Note" heading and, where the heading is unreadable (OGDC draws it inside a rule), as a column of nothing but small reference numbers left of the value columns. Each row records its panel and the section heading it sits under ("NON - CURRENT LIABILITIES"). |
| Unlabelled totals | A balance-sheet figure printed without a label is named only when arithmetic proves it: it equals the sum of the rows directly above it in the same panel and column (nested totals first replace their rows; rounding of one unit per figure is tolerated), and "Total" + its section heading is a section total in the taxonomy (total equity, non-current and current assets, non-current and current liabilities, total liabilities). When a later figure of the same section adds up an earlier one (OGDC's fixed-assets subtotal inside non-current assets), only the outer one is the section total. A figure that adds up totals of different sections is named only when they prove it: non-current + current liabilities = total liabilities, non-current + current assets = total assets, equity + liabilities = total equity and liabilities. Headings never name those. The candidate's label reads `[no label] total under '<heading>'` (or `[no label] total assets`) and carries a `subtotal_inferred` warning. A figure that does not add up stays unmapped. |
| Company | The company's registered name, or one of its aliases (for example MARI's former name, Mari Petroleum Company Limited, added with extractor 0.5.0), must appear in the document's text. Otherwise every candidate is blocked with `company_identity_unconfirmed`. |

Every step is recorded in the candidate's `transformation` list.

## Issues and statuses

A candidate is `blocked` if it has any **error**. It can then only be
rejected. Otherwise it is `pending_review`. **Warnings** must be acknowledged
(`acknowledge_warnings: true`) to approve. A decided candidate is `approved`
or `rejected`. A candidate an extraction replaced before it was decided is
`superseded` (see Failure behavior).

| Code | Severity | Meaning |
|---|---|---|
| `unmapped_label` | error | Label not in the taxonomy (or carries its own sign) |
| `missing_unit` | error | No currency/scale declaration applies |
| `ambiguous_period` | error | Column heading lacks a period length or date, or has several |
| `ambiguous_scope` | error | Heading does not say consolidated or unconsolidated |
| `invalid_number` | error | Value is not a well-formed number |
| `missing_page_reference` | error | Value not tied to a page |
| `company_identity_unconfirmed` | error | Neither the company's registered name nor any of its aliases was found in the document |
| `period_after_document_period` | error | Period ends after the document's stated reporting period |
| `duplicate_in_document` | error | Same item, period and value read twice in the document |
| `conflicting_values` | error | Another document, the same document or an approved fact reports a different value for the same item and period |
| `reconciliation_failed` | error | Balance sheet or cash movement does not reconcile. A warning for gross profit and for total equity and liabilities = equity + liabilities sections, which an item printed between equity and liabilities can break |
| `fact_contract_violation` | error | Fails the financial-fact contract (for example period length) |
| `sign_ambiguous` | error | Outflow/decrease label but the value is printed without parentheses, or revenue printed in parentheses (OCR can pair a revenue label with the next line's figures) |
| `already_approved` | error | A re-extraction found an item already approved from this document |
| `nil_value` | warning | A dash was read as 0 |
| `scope_inferred` | warning | Unlabelled statement read as unconsolidated (see Scope above) |
| `scope_single_set` | warning | Unlabelled statement read as unconsolidated because the document labels no statement consolidated (see Scope above) |
| `unit_inferred` | warning | The statement's unit line could not be read; the unit every other statement in the document declares was used (see Scale and currency above) |
| `subtotal_inferred` | warning | A figure printed without a label was named a section total by arithmetic (see Unlabelled totals above). Check the total on the page |
| `ocr_value` | warning | Read by OCR. Compare with the page image |
| `fiscal_year_mismatch` | warning | Cumulative period does not start at the company's fiscal year start |
| `currency_inferred` | warning | The unit line states only a scale ("Amounts in thousand"); the company's reporting currency was assumed |

Conflicts are re-evaluated whenever evidence changes. Rejecting the wrong
one of two conflicting values unblocks the other, and that re-evaluation is
recorded as a `revalidated` review event.

Which warnings the automatic-approval policy accepts, and for which
companies, is listed in [review.md](review.md#automatic-approval-by-corroboration).
Every other warning needs a person.

## Audit trail

For reviewing many values at once, see [review.md](review.md) (batch review).

- `candidate_review_events`: every approval, rejection, re-validation and supersession, with actor, note and status change. Decisions also record the `batch_id` (if any) and an `evidence` snapshot of the source.
- `fact_verification_events`: the created fact's history (`provisional`, then `verified`, with the reviewer's note).
- `document_pages`: the original text of every page, as read by each job.
- `ingestion_jobs`: the extractor version, warnings, reconciliation results, and failure code and message.

## Failure behavior

- Files larger than `FINURA_MAX_UPLOAD_BYTES` (default 50 MiB) are refused (`413`).
- Files that are not PDFs are refused (`415`). Unreadable, encrypted (`encrypted_pdf`) or empty (`empty_pdf`) PDFs, and PDFs with more pages than `FINURA_MAX_PDF_PAGES` (default 600; `too_many_pages`), are refused at registration (`422`). Nothing is stored.
- Re-registering identical bytes returns `409 duplicate_document` with the existing id.
- Parsing runs in a separate process with a timeout (`FINURA_EXTRACTION_TIMEOUT_SECONDS`, default 300; `extraction_timeout`) and a memory limit (`FINURA_EXTRACTION_MEMORY_LIMIT_MB`, default 2048; `extraction_memory_limit`).
- If storing results fails, the job is marked `failed` and none of its pages or candidates are kept. A failed job can be retried with a new job.
- **Re-extraction** (after an extractor or taxonomy fix): `POST /documents/{id}/ingestion-jobs?reextract=true`, or `python -m finura.cli extract --document <id> --reextract [--ocr]`. When the new job's results are stored, the earlier jobs' undecided candidates become `superseded`, with an audit event, in the same transaction. Approved facts are never touched. A new candidate that repeats an approved fact from the same document is blocked with `already_approved`. If re-extraction fails, nothing changes.
- Jobs interrupted by a restart are marked `failed` (`interrupted`) by `python -m finura.cli recover-jobs`, which the Docker image runs at startup.

## Extractor versions

Every job records the extractor version (`EXTRACTOR_VERSION` in
`extraction/types.py`). The current version is **0.5.0**. Re-extract a
document to read it with a newer version.

- **0.5.0 (2026-12-05)**, for OGDC's and MARI's 2019 to 2024 quarterlies:
  - A document that labels no statement consolidated is read as the company's
    own statements (`scope_single_set`).
  - A statement whose unit line cannot be read takes the one unit every other
    statement in the document declares (`unit_inferred`).
  - MARI's former name (Mari Petroleum Company Limited) is an alias, so its
    older reports confirm the company's identity.
- **0.4.0 (2026-11-15)**, for the PSX results reports of EFERT, OGDC, MARI and
  PPL: day-first dates, unit lines inside dash rules, note columns without a
  readable heading, column headings of only a year, "Amounts in thousand"
  (`currency_inferred`), nested and combined unlabelled totals, revenue never
  negative, and the oil and gas concepts. FFC's three reports extracted
  exactly as before.
- **0.3.0 (2026-10-30):** unlabelled balance-sheet totals named by
  arithmetic (below).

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

- Layout reconstruction has been tested on synthetic PDFs, FFC's three
  reports, the 13 PSX results reports of EFERT, OGDC, MARI and PPL
  (extractor 0.4.0) and their 2019 to 2024 quarterlies (0.5.0). OCR of
  scanned pages can still split a line so a label meets the wrong figures
  (seen once, on PPL's December 2025 quarter); the reconciliation checks,
  cross-report arithmetic and the revenue sign rule catch the cases seen so
  far, but check OCR values against the page.
- Whole annual reports are not read well. Where a company filed its whole
  annual report as its annual results, the extractor reads the multi-year
  summary pages and misses the statements' column headers, so their values
  are blocked. A report over `FINURA_MAX_PDF_PAGES` (FFC's, 608 pages) is not
  registered at all. See [pending.md](pending.md).
- Unlabelled totals are named only on balance sheets: section totals, and
  totals of sections their components prove. Unlabelled subtotals within a
  section (FFC's revenue reserves, OGDC's fixed assets) stay unmapped. OCR
  errors in a component stop the total from being named.
- No reviewer override: a reviewer cannot correct a concept, period or unit.
  An imperfect candidate can only be rejected. Fix the extractor or taxonomy,
  then re-extract.
- Batch review exists ([review.md](review.md)), but each value should still be checked against the page before its batch is confirmed.
- Only PKR is recognized. Restatements are not modeled yet. A restated
  comparative shows up as `conflicting_values`.
- The web app and the reports API list reports from the owner's market
  database only (from Feb 2026). Older reports need the CLI's `--source`.
