"""Registered evidence sources and the outcome of reviewing their terms.

A source may only be used for automated retrieval when its ``access_policy`` is
``permitted``. See docs/source-policy.md for the review notes behind each entry.
"""

from dataclasses import dataclass

from finura.sources.models import AccessMethod, AccessPolicy, SourceCategory


@dataclass(frozen=True)
class SourceSeed:
    code: str
    name: str
    provider: str
    category: SourceCategory
    access_method: AccessMethod
    access_policy: AccessPolicy
    base_url: str | None
    terms_url: str | None
    terms_summary: str
    attribution: str | None
    supported_data_types: tuple[str, ...]


SOURCES: tuple[SourceSeed, ...] = (
    SourceSeed(
        code="manual_upload",
        name="Manual document upload",
        provider="Finura user",
        category=SourceCategory.MANUAL_UPLOAD,
        access_method=AccessMethod.MANUAL_UPLOAD,
        access_policy=AccessPolicy.PERMITTED,
        base_url=None,
        terms_url=None,
        terms_summary=(
            "Documents supplied by the user. They pass through the same extraction, "
            "provenance and validation pipeline as retrieved documents."
        ),
        attribution=None,
        supported_data_types=("financial_statements", "announcements"),
    ),
    SourceSeed(
        code="test_fixture",
        name="Versioned test fixture",
        provider="Finura repository",
        category=SourceCategory.TEST_FIXTURE,
        access_method=AccessMethod.FIXTURE_FILE,
        access_policy=AccessPolicy.PERMITTED,
        base_url=None,
        terms_url=None,
        terms_summary=(
            "Documents committed to the repository for deterministic tests. Facts from "
            "fixtures are labeled as fixture data and never presented as live data."
        ),
        attribution=None,
        supported_data_types=("financial_statements", "market_data"),
    ),
    SourceSeed(
        code="psx_data_portal",
        name="PSX Data Portal",
        provider="Pakistan Stock Exchange Limited",
        category=SourceCategory.MARKET_DATA,
        access_method=AccessMethod.HTTP_HTML,
        access_policy=AccessPolicy.RESTRICTED,
        base_url="https://dps.psx.com.pk",
        terms_url="https://dps.psx.com.pk",
        terms_summary=(
            "Terms of use (reviewed 2026-10-29) allow a single personal, non-commercial "
            "copy, prohibit caching and framing, and prohibit dissemination or "
            "commercial use of market data without a PSX licence. Not used for "
            "automated retrieval until a licence or written permission is obtained."
        ),
        attribution="Pakistan Stock Exchange Limited",
        supported_data_types=("company_identity", "market_data", "announcements"),
    ),
    SourceSeed(
        code="sarmaaya_price_history",
        name="Sarmaaya price history API (beta)",
        provider="Sarmaaya",
        category=SourceCategory.MARKET_DATA,
        access_method=AccessMethod.PUBLIC_API,
        access_policy=AccessPolicy.PERMITTED,
        base_url="https://beta-restapi.sarmaaya.pk",
        terms_url=None,
        terms_summary=(
            "Used at the project owner's direction (2026-10-30) without a terms review. "
            "An unauthenticated beta endpoint with no published terms or robots policy "
            "for the API host; it may change or disappear. Daily prices, volumes and "
            "market capitalisation for PSX symbols. Prices are third-party market data, "
            "used for the owner's own analysis and not redistributed. The current "
            "day's row may be intraday and is stored as not final."
        ),
        attribution="Price data: Sarmaaya (sarmaaya.pk)",
        supported_data_types=("market_data",),
    ),
    SourceSeed(
        code="tickeranalysts",
        name="Ticker Analysts company pages",
        provider="Ticker Analysts",
        category=SourceCategory.MARKET_DATA,
        access_method=AccessMethod.HTTP_HTML,
        access_policy=AccessPolicy.PROHIBITED,
        base_url="https://tickeranalysts.com",
        terms_url=None,
        terms_summary=(
            "Retired 2026-12-05 at the project owner's direction: figures rounded to PKR "
            "million, as originally reported (not restated), with vendor groupings (oil and "
            "gas cost of sales) that misled the AI analyst. Full-precision sources (scstrade, "
            "stockanalysis, pyPSX) cover the same items. Used from 2026-10-30; its stored "
            "figures were deleted."
        ),
        attribution="Financial data: Ticker Analysts (tickeranalysts.com)",
        supported_data_types=("financial_statements",),
    ),
    SourceSeed(
        code="psxterminal",
        name="PSX Terminal financials pages",
        provider="PSX Terminal",
        category=SourceCategory.MARKET_DATA,
        access_method=AccessMethod.HTTP_HTML,
        access_policy=AccessPolicy.PROHIBITED,
        base_url="https://psxterminal.com",
        terms_url=None,
        terms_summary=(
            "Retired 2026-12-05 at the project owner's direction: figures printed to two "
            "decimals of a billion or trillion (OGDC total equity and liabilities '1.85T', "
            "about PKR 5bn either way) with the vendor's own groupings, shown to the AI "
            "analyst as if exact. Used from 2026-10-30; its stored figures were deleted."
        ),
        attribution="Financial data: PSX Terminal (psxterminal.com)",
        supported_data_types=("financial_statements",),
    ),
    SourceSeed(
        code="scstrade",
        name="SCS Trade company financials pages",
        provider="Standard Capital Securities",
        category=SourceCategory.MARKET_DATA,
        access_method=AccessMethod.HTTP_HTML,
        access_policy=AccessPolicy.PERMITTED,
        base_url="https://www.scstrade.com",
        terms_url=None,
        terms_summary=(
            "Used at the project owner's direction (2026-11-15) without a terms review. "
            "No robots.txt. The yearly and quarterly financials pages are fetched, with the "
            "table data those pages request for themselves. Third-party figures in PKR "
            "thousands (full precision), transcribed from company reports: used to corroborate "
            "facts from company documents, and only where no official figure exists as "
            "clearly labelled third-party data."
        ),
        attribution="Financial data: SCS Trade (scstrade.com), Standard Capital Securities",
        supported_data_types=("financial_statements",),
    ),
    SourceSeed(
        code="stockanalysis",
        name="Stock Analysis PSX financial statements",
        provider="Stock Analysis (data: S&P Global Market Intelligence)",
        category=SourceCategory.MARKET_DATA,
        access_method=AccessMethod.HTTP_HTML,
        access_policy=AccessPolicy.PERMITTED,
        base_url="https://stockanalysis.com",
        terms_url=None,
        terms_summary=(
            "Used at the project owner's direction (2026-12-05) without a terms review. "
            "robots.txt disallows only /e/ and /p/; the income statement, balance sheet and "
            "cash flow pages under /quote/psx/ are fetched, annual and quarterly. Third-party "
            "figures in whole rupees (full precision), transcribed from company reports by "
            "S&P Global: used to corroborate facts from company documents, and only where no "
            "official figure exists as clearly labelled third-party data."
        ),
        attribution=(
            "Financial data: Stock Analysis (stockanalysis.com), S&P Global Market Intelligence"
        ),
        supported_data_types=("financial_statements",),
    ),
    SourceSeed(
        code="pypsx",
        name="pyPSX yearly financial statements",
        provider="pyPSX",
        category=SourceCategory.MARKET_DATA,
        access_method=AccessMethod.PUBLIC_API,
        access_policy=AccessPolicy.PERMITTED,
        base_url="https://paper-api.pypsx.com",
        terms_url="https://docs.pypsx.com",
        terms_summary=(
            "Used at the project owner's direction (2026-12-05) with the owner's free "
            "paper-trading API key. The terms forbid reselling or redistributing bulk market "
            "data. GET /v1/fundamentals/{symbol}: yearly statements of the companies' own "
            "(unconsolidated) accounts in rupees, whole thousands: used to corroborate facts "
            "from company documents, and only where no official figure exists as clearly "
            "labelled third-party data."
        ),
        attribution="Financial data: pyPSX (pypsx.com)",
        supported_data_types=("financial_statements",),
    ),
    SourceSeed(
        code="psx_announcements",
        name="PSX company announcements (result PDFs)",
        provider="Pakistan Stock Exchange Limited",
        category=SourceCategory.COMPANY_DISCLOSURE,
        access_method=AccessMethod.HTTP_DOCUMENT,
        access_policy=AccessPolicy.PERMITTED,
        base_url="https://dps.psx.com.pk/download/document/",
        terms_url="https://dps.psx.com.pk",
        terms_summary=(
            "The financial-results PDFs companies file with PSX (the same documents as their "
            "published reports). Links come from the owner's market database. The PSX terms "
            "restrict automated use; the project owner accepted that (2026-11-14). "
            "dps.psx.com.pk publishes no robots.txt. Downloaded one at a time, only when asked."
        ),
        attribution="Pakistan Stock Exchange Limited",
        supported_data_types=("financial_statements",),
    ),
    SourceSeed(
        code="owner_market_database",
        name="Owner's market database: dividend history",
        provider="Project owner's market database (Sarmaaya-sourced)",
        category=SourceCategory.MARKET_DATA,
        access_method=AccessMethod.DATABASE,
        access_policy=AccessPolicy.PERMITTED,
        base_url=None,
        terms_url=None,
        terms_summary=(
            "The owner's MySQL database (2026-11-14), read as the read-only user finura_ro over "
            "verified TLS. Every row is Sarmaaya-sourced third-party data: dividends are shown "
            "labelled as such and are never verified facts. Ex-dates of 1 January are the "
            "database's year-only placeholders (2015 to 2019), not real ex-dates."
        ),
        attribution="Dividend data: Sarmaaya, via the owner's market database",
        supported_data_types=("dividends",),
    ),
)
