# Pending work

Last updated: 2026-12-05. What is done is in [progress.md](progress.md); this
file lists what is left, in the recommended order. Each item says what it
needs, what it unlocks and when it counts as done.

**Direction (owner, 2026-12-05).** The long-term aim is an AI market-intelligence
platform for Pakistani investors along the lines of walltrade.markets. For now:

- a personal research tool (no accounts, billing or multi-user work);
- the same two sectors and five companies (FFC, EFERT, OGDC, MARI, PPL) until
  their figures are deeply validated, back-tested and highly accurate; then the
  KMI-30, then the KSE-100;
- PSX stocks only (no mutual funds, commodities or crypto).

Accuracy and validation come before breadth.

Phase 3 (financial engine) is complete as of 2026-11-29: metrics, valuation
multiples, discounted cash flow and dividend discount models with scenarios
and sensitivity, and the dividend analysis. Steps 2 to 4 of the multi-source
plan are done. Much of what Phase 3 calculates is still **blocked or
provisional for lack of data**; items 1 to 3 are about that.

| # | Item | Depends on | Unlocks |
|---|---|---|---|
| 1 | [Data that blocks Phase 3 values](#1-data-that-blocks-phase-3-values) | Owner decisions, extractor work | EV / EBITDA, verified discounted cash flows, payout history |
| 2 | [Step 3 follow-ups](#2-step-3-follow-ups-more-history-more-layouts) | — | History before 2026, oil and gas lines in the metrics |
| 3 | [Dividend follow-ups](#3-dividend-follow-ups) | — | Official dividends per share |
| 4 | [First model runs](#4-first-model-runs-owner) | Owner | Fair values in the report, brief and analyst |
| 5 | [Review backlog decisions](#5-review-backlog-decisions-owner) | Owner | The last balance-sheet gaps |
| 6 | [Phases 4 to 8](#6-phases-4-to-8) | Phase 3 | Research runs, AI analyst, more companies |
| 7 | [Engineering loose ends](#7-engineering-loose-ends) | — | Confidence that the app keeps working |

## 1. Data that blocks Phase 3 values

On 2026-11-29 EV / EBITDA is blocked for all five companies, and several
models and payout ratios are blocked or provisional:

- **Oil and gas borrowings (owner decision and extractor work):**
  - OGDC prints no borrowings line at all (it has no borrowings; "Long term
    loans- secured" is an asset). Net debt, debt ratios and EV / EBITDA block
    on the missing line. Decide whether a borrowing line absent from a
    verified balance sheet counts as zero.
  - MARI and PPL print "Long term financing" and "Current portion (maturity)
    of long term financing", which the taxonomy doesn't map to borrowings yet.
    Mapping them needs a new extractor version and re-extraction, then review.
- **Share capital (EFERT and PPL standalone):** not verified, so their
  standalone market capitalisation, price to book, discounted cash flow and EV
  / EBITDA block. The candidates are in the review backlog.
- **FFC FY2025 and FY2024:** tickeranalysts and psxterminal (both retired 2026-12-05) disagreed on profit
  before tax, operating cash flow and EPS, so FFC's EV / EBITDA, consolidated
  discounted cash flow and FY2022 to FY2024 payout are blocked. The FY2024 and
  FY2025 annual reports would settle them.
- **Annual cash flow:** no company has a verified annual operating cash flow or
  capital expenditure; every discounted cash flow is provisional
  (psxterminal's two years, tickeranalysts' for FFC). Annual reports again.
- **Depreciation and amortisation:** only scstrade's (FFC, EFERT, OGDC). MARI
  and PPL have none. OGDC's cash flow statement lists depreciation and
  amortisation lines that the taxonomy doesn't map yet.

## 2. Step 3 follow-ups: more history, more layouts

Step 3 is done for every results report announced since Feb 2026 (see
[progress.md](progress.md#step-3-reports-for-all-five-companies-complete-2026-11-15)).
What it did not cover:

- **Older reports:** the market database lists announcements from Feb 2026
  only and Sarmaaya's listing from 2025. PSX's financials site
  (`--source psx-financials`, 2026-11-30) lists everything back to 2013; the
  2019 to 2024 quarterlies were fetched on 2026-11-30.
- **Full annual reports are not read:** where a company filed its whole
  annual report as the annual results (FFC 608 pages, OGDC 414, MARI 217, PPL
  FY2025), the extractor reads the multi-year summary pages and misses the
  statements' column headers, so their values are blocked (never used).
  FFC's is over the 600-page limit (`FINURA_MAX_PDF_PAGES`) and was not
  registered. Reading them needs page selection (the statements' pages only)
  and the annual-report layouts; the comparatives in the 2025 and 2026
  quarterly reports cover FY2024 and FY2025 balance sheets meanwhile.
- **Downloads that failed (2026-11-29):** PSX or the listing could not be
  reached for OGDC's March 2025 quarter and MARI's listing (its March and
  December 2025 quarters). Run the same `reports fetch --source sarmaaya`
  command again.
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

## 3. Dividend follow-ups

The dividend analysis is done (2026-11-29, see
[calculations.md](calculations.md#dividend-analysis-3c)). Still open:

- **Official dividends per share** from the directors' report and the notes,
  which the extractor doesn't read yet. An official value would replace the
  third-party one.
- **Unmatched years:** OGDC FY2026's dividends in the market database sum to
  16.975 against scstrade's 17.00 (the 6 Mar 2026 dividend is 4.225 there), and
  PPL FY2025's to 5.5 against 7.50 (an interim seems to be missing). Check the
  companies' announcements; until then nothing is calculated for those years.
- **scstrade lags:** PPL's distributions stop at FY2025, so its FY2026
  dividends aren't analysed yet. Refresh scstrade after each results
  season (`finura.cli observations --symbol X --source scstrade --save`).
- **Trailing dividend yield** (a valuation multiple) uses dividends as paid; a
  bonus issue in the last twelve months would understate it. None of the five
  has had one since MARI's in 2024.

## 4. First model runs (owner)

No discounted cash flow or dividend discount run is stored: the assumptions
(cost of equity, growth, terminal growth, payout, forecast years) are the
owner's, entered per run in the Valuation tab or with
`finura.cli valuation-models`. Note that a one-year free cash flow base is
sensitive to lumpy capital expenditure (MARI FY2026: PKR 8.4bn after 96.5bn of
capital expenditure).

## 5. Review backlog decisions (owner)

These need a person because the right answer is a judgement:

- **Decided 2026-11-15:** the standalone inference (`scope_inferred`) for
  EFERT, OGDC and MARI, and EFERT's PKR currency (`currency_inferred`). Policy
  `corroboration-v3` accepts them and approved 395 values (see
  [review.md](review.md#first-run-of-v3-2026-11-15)).
- **12 pending values scstrade disagrees with** (FFC 2, EFERT 5, PPL 5):
  mostly OCR misreads in candidates, to correct or reject by hand on the review
  page.
- **Decided 2026-11-29:** the standalone inference for FFC. Policy
  `corroboration-v4` approved 115 FFC standalone values; the rest of FFC's
  standalone candidates need another corroboration or a person.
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
- **5. AI (started 2026-11-29):** the analyst chat answers questions with a
  local Ollama model over a fact sheet built from the company brief, streams
  the answer, and flags figures the sheet does not contain (see
  [progress.md](progress.md#phase-5-started-the-ai-analyst-2026-11-29)).
  Still to do:
  - Follow-up questions that see the earlier answers (each question stands
    alone today).
  - Tool calls (for example metric definitions, a statement on request)
    instead of one fixed sheet.
  - A written report per company, saved with the brief version it used.
  - Speed is solved by Gemini (seconds per answer, 2026-11-30). Ollama stays
    the offline option; on this machine's CPU it takes minutes per answer.
  - Market defaults are dated (`valuation/defaults.py`): refresh the PIB yield
    when rates move, and rerun `valuation-models --defaults`. Model runs go out
    of date with every new price; nothing reruns them on a schedule yet.
  - Discounted cash flow is blocked for most companies by verified cash flow
    and share capital gaps; older reports (below) should close several.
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
- **Third-party figures:** refresh scstrade, stockanalysis and pyPSX from each
  company page's Evidence tab after each results season. tickeranalysts and
  psxterminal were retired on 2026-12-05 (rounded and misleading figures).
- **Docker image builds** on this machine sometimes fail on DNS lookups in
  Docker Desktop. Retry `docker compose up -d --build api web`.

### Owner actions outside Finura

- Consider rotating the Aiven `avnadmin` password. It was shared in a chat
  session, and the funds app's `.env` must be updated if you do. Finura uses
  its own `finura_ro` user and is unaffected.
- The funds app's database URL has `useSSL=false`, and the server accepts
  unencrypted connections. Consider requiring TLS there, using the same CA
  file.
