"""Results reports as PSX's financials site lists them (``financials.psx.com.pk``).

``POST {base}/annQtrStmts.php`` with the form ``name=get_comp_data&smbCode=FFC``
returns a JSON array (served as text/html) of a company's filings back to
2013: ``{"Reports": "<a href=\\"lib/DownloadPDF.php?id=227020\\">Annual</a>",
"period_ended": "2023", "posting_date": "2024-03-05"}``. Types are "Annual"
and "Quarterly" (half years are "Quarterly"). An annual filing gives only its
year, so its period end is the company's fiscal year end in that year. The
listing does not say consolidated or standalone; the reports carry both.

The site's numeric ids are PSX's document numbers, so the PDF is taken from
``dps.psx.com.pk/download/document/<id>.pdf``, like every other report. Older
filings with text ids (``FFC-ANNUAL-2013``) are left out. Annual filings are
usually the whole annual report (hundreds of pages), which the extractor does
not read well yet, so callers can ask for the quarterly ones only.
"""

import calendar
import json
import re
from collections.abc import Iterable
from datetime import date

import httpx

from finura.core.errors import UpstreamError
from finura.reports.market_database import ResultAnnouncement, report_title
from finura.sources import http
from finura.sources.sarmaaya import MarketDataError, validate_symbol

SOURCE_NAME = "PSX's financials site"
KINDS = frozenset({"Annual", "Quarterly"})
_LINK = re.compile(r"DownloadPDF\.php\?id=(\d+)[^>]*>\s*(Annual|Quarterly)\s*<", re.IGNORECASE)


class FinancialsListingError(UpstreamError):
    """The listing could not be used. The message is safe to show users."""

    code = "report_listing_unavailable"


def _year_end(year: int, year_end_month: int) -> date:
    return date(year, year_end_month, calendar.monthrange(year, year_end_month)[1])


def _period_end(text: str, kind: str, year_end_month: int, index: int) -> date:
    try:
        if kind == "Annual" and re.fullmatch(r"\d{4}", text):
            return _year_end(int(text), year_end_month)
        return date.fromisoformat(text[:10])
    except ValueError as exc:
        raise FinancialsListingError(f"report {index}: invalid period end {text!r}") from exc


def parse_listing(
    body: bytes,
    symbol: str,
    *,
    year_end_month: int,
    document_prefix: str,
    kinds: frozenset[str] = KINDS,
) -> list[ResultAnnouncement]:
    """The filings with a numeric PSX document id. A malformed listing fails as a whole."""
    try:
        items = json.loads(body)
    except ValueError as exc:
        raise FinancialsListingError("PSX's financials site returned invalid JSON") from exc
    if not isinstance(items, list):
        raise FinancialsListingError("PSX's financials site returned no report list")
    announcements: list[ResultAnnouncement] = []
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise FinancialsListingError(f"report {index}: not an object")
        link = _LINK.search(str(item.get("Reports", "")))
        if link is None:
            continue  # an old filing with a text id, or no file
        reference, kind = link.group(1), link.group(2).capitalize()
        if kind not in kinds:
            continue
        period_end = _period_end(str(item.get("period_ended", "")), kind, year_end_month, index)
        try:
            posted_on = date.fromisoformat(str(item.get("posting_date", ""))[:10])
        except ValueError as exc:
            raise FinancialsListingError(f"report {index}: invalid posting date") from exc
        announcements.append(
            ResultAnnouncement(
                reference=reference,
                symbol=symbol,
                title=report_title(kind, period_end),
                posted_on=posted_on,
                period_end=period_end,
                pdf_url=f"{document_prefix}{reference}.pdf",
            )
        )
    return announcements


def report_announcements(
    symbol: str,
    years: Iterable[int],
    *,
    year_end_month: int,
    base_url: str,
    document_prefix: str,
    timeout_seconds: float,
    retries: int,
    kinds: frozenset[str] = KINDS,
    transport: httpx.BaseTransport | None = None,
) -> list[ResultAnnouncement]:
    """The company's filings for the periods ending in ``years``, oldest posting first."""
    try:
        symbol = validate_symbol(symbol)
    except MarketDataError as exc:
        raise FinancialsListingError(exc.message) from exc
    wanted = set(years)
    with http.client(
        accept="application/json, text/html", timeout_seconds=timeout_seconds, transport=transport
    ) as session:
        response = http.send(
            session,
            "POST",
            f"{base_url.rstrip('/')}/annQtrStmts.php",
            data={"name": "get_comp_data", "smbCode": symbol},
            retries=retries,
            error=FinancialsListingError,
            source_name=SOURCE_NAME,
        )
    found = parse_listing(
        response.content,
        symbol,
        year_end_month=year_end_month,
        document_prefix=document_prefix,
        kinds=kinds,
    )
    unique = {
        a.pdf_url: a for a in found if a.period_end is not None and a.period_end.year in wanted
    }
    return sorted(unique.values(), key=lambda a: (a.posted_on, a.reference))
