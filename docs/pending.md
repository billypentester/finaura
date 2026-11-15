# Pending work

Last updated: 2026-11-15. What is done is in [progress.md](progress.md); this
file lists what is left, in the recommended order. Each item says what it
needs, what it unlocks and when it counts as done.

Step 2 (automatic approval by corroboration) is done: policy
`corroboration-v1` approved 122 of the 537 pending FFC candidates and now runs
after every ingestion. See [review.md](review.md#automatic-approval-by-corroboration).
Step 3 (reports for all five companies) is done: 13 PSX results reports were
fetched for EFERT, OGDC, MARI and PPL; see [progress.md](progress.md).
Step 4 (dividends and provisional metrics from third-party figures) is done;
see [progress.md](progress.md#step-4-dividends-and-provisional-metrics-complete-2026-11-15).

| # | Item | Depends on | Unlocks |
|---|---|---|---|
| 1 | [Step 3 follow-ups](#1-step-3-follow-ups-more-history-more-layouts) | — | History before 2026, oil and gas lines in the templates |
| 2 | [Step 4: dividends and third-party fallback in metrics](#2-step-4-dividends-and-third-party-fallback-in-metrics) (done; follow-ups) | — | Official dividends, bonus adjustment |
| 3 | [3b: valuation](#3-3b-valuation) (multiples done; models left) | Owner-entered assumptions per run | Fair value ranges in the report and analyst |
| 4 | [3c: dividend analysis](#4-3c-dividend-analysis) | Step 4 | Yield, payout and coverage history |
| 5 | [Review backlog decisions](#5-review-backlog-decisions-owner) | Owner | FFC's standalone statements, the last balance-sheet gaps |
| 6 | [Phases 4 to 8](#6-phases-4-to-8) | Phase 3 | Research runs, AI analyst, more companies |
| 7 | [Engineering loose ends](#7-engineering-loose-ends) | — | Confidence that the app keeps working |

## 1. Step 3 follow-ups: more history, more layouts

Step 3 is done for every results report announced since Feb 2026 (see
[progress.md](progress.md#step-3-reports-for-all-five-companies-complete-2026-11-15)).
What it did not cover:

- **Older reports:** the market database lists announcements from Feb 2026
  only, so MARI's and OGDC's earlier FY2026 quarters and every company's
  previous annual reports are missing. They come from company investor
  relations pages or PSX, by upload or a new retriever.
- **Oil and gas in metrics:** the statement templates show the exploration
  and production lines (royalty, exploration expenditure, development and
  production assets, ...) since 2026-11-15, but no metric uses them yet.
- **OCR line splits:** on PPL's scanned December 2025 quarter, OCR paired the
  "Revenue" label with the operating-expenses figures. The revenue sign rule
  blocks those values; a layout fix would recover them.
- **The OGDC annual report** ran no reconciliation check: its totals print
  without labels in a layout the subtotal rules don't name yet.
- **New reports:** run `finura.cli reports fetch --symbol X --ocr` after each
  results season, or use "Find new reports" on the company page. There is no
  schedule (Phase 4).

## 2. Step 4: dividends and third-party fallback in metrics

Done 2026-11-15 (see [progress.md](progress.md#step-4-dividends-and-provisional-metrics-complete-2026-11-15)).
What is still open:

- **Official dividends per share** from the directors' report and the notes,
  which the extractor doesn't read yet. An official value would replace the
  third-party one.
- **Bonus issues:** the market database lists cash dividends only, so earlier
  dividends per share are not adjusted (MARI's 2024 bonus issue). scstrade's
  distributions grids list bonus and right issues; the adapter doesn't read
  them yet.
- **Vendor disagreements:** tickeranalysts and psxterminal disagree on FFC's
  FY2024 and FY2025 gross profit and profit before tax, so those metrics stay
  blocked until the 2024 and 2025 annual reports are in Finura.

## 3. 3b: valuation

Multiples are done (2026-11-15, see [progress.md](progress.md#3b-valuation-multiples-complete-2026-11-15-models-not-started)).
What is left:

- **Models:** discounted cash flow, dividend discount, bear/base/bull
  scenarios and sensitivity tables.
- **Assumptions:** discount rate, growth and payout are **entered per run** by
  the owner and stored with it; Finura ships no default rates (owner decision,
  2026-11-15).
- **EV/EBITDA:** needs depreciation and amortisation, which the extractor
  doesn't read from the cash flow statement or notes yet. scstrade's annual
  depreciation and amortisation are stored (unmapped) and could stand in as
  provisional figures once a concept exists.
- **Analyst:** the analyst reply doesn't show valuation yet.

**Rules:** deterministic and versioned, blocks when inputs are missing, no
buy, hold or sell wording (see the README disclaimer).

## 4. 3c: dividend analysis

**Covers:**
- Dividend per share history.
- Yield on the latest final price.
- Payout ratio and cover against verified EPS.
- Consistency over years.

**Needs:** step 4 dividends, and annual EPS from verified facts.

## 5. Review backlog decisions (owner)

These need a person because the right answer is a judgement:

- **Decided 2026-11-15:** the standalone inference (`scope_inferred`) for
  EFERT, OGDC and MARI, and EFERT's PKR currency (`currency_inferred`). Policy
  `corroboration-v3` accepts them and approved 395 values (see
  [review.md](review.md#first-run-of-v3-2026-11-15)).
- **12 pending values scstrade disagrees with** (FFC 2, EFERT 5, PPL 5):
  mostly OCR misreads in candidates, to correct or reject by hand on the review
  page.
- **FFC `scope_inferred` (313 candidates):** the same standalone inference,
  not yet decided for FFC. Accepting it means adding FFC to
  `OWNER_ACCEPTED_WARNINGS` (a new policy version). It unlocks about 115
  standalone values that are already corroborated and blocked by nothing else.
- **Cross-report sums that fail (EFERT 12, PPL 45):** EFERT's 2025 nine-month
  administrative expenses and other income in the 9M 2026 report differ from
  H1 + Q3 of the earlier reports by about PKR 556 million (a reclassified
  comparative or an OCR misread; check page 5). PPL's are the OCR line split
  above.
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
  impossible values). Reject in bulk, or leave them; they never become facts.
- **Values only one report states (281):** for example the balance sheets at
  30 Jun and 30 Sep 2026 and the H1 and 9M cash flows. Nothing corroborates
  them until a later report repeats them as comparatives (the 2026 annual
  report will), so until then they need a manual review.
- **Vendor differences (10):** tickeranalysts' quarterly profit before tax and
  tax for Q2 and Q3 differ from the reports by PKR 7 to 20 million (probably
  the levies grouping), and its Q2 2025 EPS is 14.28 against 13.83. Check and
  approve by hand, or accept that the vendor groups levies differently.

## 6. Phases 4 to 8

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
  - Its input is the company brief (`GET /companies/{symbol}/brief`): one
    fixed shape for every company, each figure marked verified or third-party,
    with caveats. Results and outlook must cite it.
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

## 7. Engineering loose ends

- **CI:** `.github/workflows/ci.yml` has never been seen to run on GitHub.
  Push, then confirm it passes.
- **Browser tests:** none yet. The web app is covered by unit tests and manual
  checks only.
- **tickeranalysts observations:** stored for FFC (1,995 values, 2026-11-14)
  but not for EFERT, OGDC, MARI or PPL, because the site couldn't be reached
  from the development sandbox. Refresh them from each company page's
  Evidence tab; metrics then recalculate with them as provisional inputs.
- **Docker image builds** on this machine sometimes fail on DNS lookups in
  Docker Desktop. Retry `docker compose up -d --build api web`.

### Owner actions outside Finura

- Consider rotating the Aiven `avnadmin` password. It was shared in a chat
  session, and the funds app's `.env` must be updated if you do. Finura uses
  its own `finura_ro` user and is unaffected.
- The funds app's database URL has `useSSL=false`, and the server accepts
  unencrypted connections. Consider requiring TLS there, using the same CA
  file.
