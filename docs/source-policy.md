# Source access policy

Finura retrieves evidence only from sources whose terms permit the intended use.
Each source is registered in the `sources` table (seeded from
`services/api/src/finura/sources/reference_data.py`) with an `access_policy`:

| Policy | Meaning |
|---|---|
| `permitted` | Terms reviewed and the intended use is allowed. Automated retrieval may be implemented. |
| `restricted` | Use is limited (for example personal-use only, or a licence is required). No automated retrieval. |
| `prohibited` | Terms forbid the use. Never retrieved. |
| `under_review` | Not yet assessed. No automated retrieval. |

Rules that apply to every source:

- Never bypass authentication, access controls, rate limits or robots policies.
- Do not assume an API exists because a website shows the data.
- Record the retrieval timestamp, the source URL and the publication date for every document.
- Never present cached or fixture data as live.
- If a source is unavailable, mark the dependent information unavailable and say why.
- Manual upload is always available as a fallback. Uploaded documents go through the same pipeline.

## Registered sources

### `manual_upload` (permitted)
User-supplied documents. The person registering a document is responsible for
having obtained it legitimately. The registration records who registered it
(`registered_by`) and any restrictions they state (`usage_restrictions`).
Finura does not download anything on its own for this source.

### `test_fixture` (permitted)
Versioned documents committed to the repository for deterministic tests. Facts
derived from them carry `origin = fixture` on their source document.

### `psx_data_portal` (restricted)
Pakistan Stock Exchange Data Portal, `https://dps.psx.com.pk`.

Terms of use were reviewed on 2026-10-29 (footer of the company pages):

- "You may print or download a single, unaltered, permanent copy or one temporary copy … for your personal, non-commercial use only … Use for any other purpose is expressly prohibited."
- "PSX & CS prohibit caching, unauthorized hypertext links … and the framing of any Content."
- Legal notice: "any dissemination, transmission, sale, and commercial use of Market Data feed (on a live or delayed basis), including … stock prices, bids/asks, volumes, index levels … without acquiring respective rights/license from the PSX is strictly prohibited."
- `dps.psx.com.pk/robots.txt` returns 404. `www.psx.com.pk/robots.txt` allows all paths except `/cgi-bin/`. The robots policy permitting crawling does not override the terms of use.

**Consequence:** Finura does not automatically retrieve or store PSX prices,
volumes or page content. The company identity facts in the registry (symbol,
legal name, sector, fiscal year end, website) were checked manually against the
PSX company pages. Only those facts and the page URL are stored. A market-price
adapter needs one of the following before Phase 6:

1. a PSX market-data licence or written permission, or
2. another licensed market-data provider, or
3. user-entered prices, labeled as user-provided, with their timestamp.

Until one of these exists, valuation runs that need a current price must report
the price as unavailable rather than estimate it.

### `sarmaaya_price_history` (permitted at the project owner's direction)
Sarmaaya price-history API (beta),
`https://beta-restapi.sarmaaya.pk/api/stocks/price-history/{SYMBOL}?days={n}`.

- **Decision (2026-10-30):** the project owner chose to use this source and asked
  that its terms not be reviewed. No terms or robots policy are published for
  the API host. `sarmaaya.pk/robots.txt` allows everything except one plans
  page. The source is recorded as `permitted` on that basis.
- **Returns:** daily price, volume and market capitalisation per PSX symbol, newest first.
- **Handling:**
  - Prices are stored in `market_prices` with source URL and retrieval time.
  - The current PSX trading day's row may be intraday, so it is stored with `is_final = false` and updated by later fetches.
  - Valuation uses only the latest **final** price.
  - Final prices are never overwritten. A changed value from the source is reported as a revision.
- **Caveats:**
  - Unofficial beta endpoint that may change or disappear.
  - The underlying data is PSX market data, so it is used for the owner's own analysis and not redistributed (see the PSX notice above).
- **Cross-check (2026-10-30):** market capitalisation ÷ price gives 1,439,023,262 FFC shares on every one of 249 days, matching the PSX company page.

### psxterminal.com (assessed, not integrated)
- `robots.txt` **disallows** `/api/financials`, `/api/fundamentals`, `/api/dividends`, `/api/companies` and other `/api/` paths. Finura does not call them.
- The page `https://psxterminal.com/financials/{SYMBOL}` is allowed. Its HTML contains annual FY2025 and FY2024 statements, ratios, dividend per share and TTM figures. The quarterly and five-year views load through the disallowed API.
- The figures are a vendor's standardisation: rounded to two decimals in billions, with reclassified lines (FFC FY2025 "Cash & Equivalents" 2.18B, against 13.97B "cash and bank balances" in FFC's own consolidated statement). Suitable only as a **secondary cross-check** of well-defined totals (total assets, revenue, EPS, dividend per share), never as evidence for facts.

## Sources still to assess (Phase 2 and Phase 6)

| Source | Needed for | Status |
|---|---|---|
| Fauji Fertilizer Company investor relations (`www.ffc.com.pk`) | Official FFC financial statements (fixture and live) | Not yet reviewed. Until it is, FFC reports are used only through manual upload by the user, and none are committed to the repository |
| Engro Fertilizers investor relations (`www.engrofertilizers.com`) | EFERT comparison | Not yet reviewed |
| PSX announcements (financial results PDFs) | Primary disclosures | Covered by the PSX terms above. Restricted |
| State Bank of Pakistan publications | Policy rate, macro context | Not yet reviewed |
| Pakistan Bureau of Statistics | Macro and industry statistics | Not yet reviewed |
