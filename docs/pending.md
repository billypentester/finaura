# Pending work

Last updated: 2026-11-15. What is done is in [progress.md](progress.md); this
file lists what is left, in the recommended order. Each item says what it
needs, what it unlocks and when it counts as done.

Step 2 (automatic approval by corroboration) is done: policy
`corroboration-v1` approved 122 of the 537 pending FFC candidates and now runs
after every ingestion. See [review.md](review.md#automatic-approval-by-corroboration).
Step 3 (reports for all five companies) is done: 13 PSX results reports were
fetched for EFERT, OGDC, MARI and PPL; see [progress.md](progress.md).

| # | Item | Depends on | Unlocks |
|---|---|---|---|
| 1 | [Step 3 follow-ups](#1-step-3-follow-ups-more-history-more-layouts) | — | History before 2026, oil and gas lines in the templates |
| 2 | [Step 4: dividends and third-party fallback in metrics](#2-step-4-dividends-and-third-party-fallback-in-metrics) | Market database adapter (done in step 3) | 3c dividend analysis, fewer blocked metrics |
| 3 | [3b: valuation](#3-3b-valuation) | Verified earnings and book value (steps 2 and 3) | Fair value ranges in the report and analyst |
| 4 | [3c: dividend analysis](#4-3c-dividend-analysis) | Step 4 | Yield, payout and coverage history |
| 5 | [Review backlog decisions](#5-review-backlog-decisions-owner) | Owner | Standalone statements, the last balance-sheet gaps |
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
- **Statement templates for oil and gas:** the new concepts (royalty,
  exploration expenditure, development and production assets, ...) are
  extracted but the standard company template doesn't show them yet, and no
  metric uses them.
- **OCR line splits:** on PPL's scanned December 2025 quarter, OCR paired the
  "Revenue" label with the operating-expenses figures. The revenue sign rule
  blocks those values; a layout fix would recover them.
- **The OGDC annual report** ran no reconciliation check: its totals print
  without labels in a layout the subtotal rules don't name yet.
- **New reports:** run `finura.cli reports fetch --symbol X --ocr` after each
  results season, or use "Find new reports" on the company page. There is no
  schedule (Phase 4).

## 2. Step 4: dividends and third-party fallback in metrics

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

## 3. 3b: valuation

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

## 4. 3c: dividend analysis

**Covers:**
- Dividend per share history.
- Yield on the latest final price.
- Payout ratio and cover against verified EPS.
- Consistency over years.

**Needs:** step 4 dividends, and annual EPS from verified facts.

## 5. Review backlog decisions (owner)

These need a person because the right answer is a judgement:

- **`scope_inferred` (313 candidates):**
  - The unlabelled statements in FFC's reports are taken to be the standalone
    (unconsolidated) ones.
  - If you accept that inference once per document, the corroboration policy
    can treat the warning as acknowledged for that document (a new policy
    version, and a place to record the acceptance).
  - That unlocks the 115 standalone values that are already corroborated and
    blocked by nothing else (profit or loss 58, balance sheet 51, cash flows 6).
- **`currency_inferred` (all 466 pending EFERT values):** EFERT's statements
  say "Amounts in thousand" without a currency; Finura reads them as PKR, the
  company's reporting currency, and asks a person to confirm. If you accept
  that once (EFERT reports in PKR), it can be added to the policy's
  allowlist for EFERT, and its corroborated values approve automatically.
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
