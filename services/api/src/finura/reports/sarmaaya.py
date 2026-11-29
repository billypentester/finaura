"""Results reports as Sarmaaya's report listing names them (beta, unauthenticated).

``GET {base}/api/stocks/reports/{SYMBOL}?year={year}`` returns
``{"success": true, "response": [{"symbol", "periodEnded", "postingDate", "year",
"reportType", "attachment": [urls], "summary"}, ...]}``. ``reportType`` is ``QTR``
(quarterly and half-yearly) or ``ANN``; ``year`` is the year the period ends in.
The attachments link PSX's own PDF, which is the evidence; the listing itself is
third-party. Sarmaaya's ``summary`` (its own model's reading of the directors'
report) is not used.

It reaches further back than the owner's market database, which is how annual
reports and earlier quarters are found.
"""

import json
from collections.abc import Iterable
from datetime import date

import httpx

from finura.core.errors import UpstreamError
from finura.reports.market_database import ResultAnnouncement
from finura.sources import http
from finura.sources.sarmaaya import MarketDataError, validate_symbol

SOURCE_NAME = "Sarmaaya's report listing (third-party)"
_REPORT_TYPES = {"QTR": "Quarterly", "ANN": "Annual"}


class ReportListingError(UpstreamError):
    """The report listing could not be used. The message is safe to show users."""

    code = "report_listing_unavailable"


def _date(value: object, field: str, index: int) -> date:
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError as exc:
        raise ReportListingError(f"report {index}: missing or invalid {field}") from exc


def _pdf_url(attachments: object, document_prefix: str, index: int) -> str | None:
    if not isinstance(attachments, list):
        raise ReportListingError(f"report {index}: attachments are not a list")
    pdfs = [
        url
        for url in attachments
        if isinstance(url, str) and url.startswith(document_prefix) and url.endswith(".pdf")
    ]
    return pdfs[0] if pdfs else None


def parse_listing(body: bytes, symbol: str, *, document_prefix: str) -> list[ResultAnnouncement]:
    """The listing's reports that link a PSX PDF. A malformed listing fails as a whole."""
    try:
        payload = json.loads(body)
    except ValueError as exc:
        raise ReportListingError("the report listing returned invalid JSON") from exc
    if not isinstance(payload, dict) or payload.get("success") is not True:
        message = payload.get("message") if isinstance(payload, dict) else None
        raise ReportListingError(f"the report listing reported a failure: {message or 'no detail'}")
    items = payload.get("response")
    if not isinstance(items, list):
        raise ReportListingError("the report listing returned no report list")

    announcements: list[ResultAnnouncement] = []
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise ReportListingError(f"report {index}: not an object")
        if str(item.get("symbol", "")).upper() != symbol:
            raise ReportListingError(
                f"report {index}: symbol {item.get('symbol')!r} is not {symbol}"
            )
        kind = _REPORT_TYPES.get(str(item.get("reportType")))
        if kind is None:
            raise ReportListingError(
                f"report {index}: unknown report type {item.get('reportType')!r}"
            )
        period_end = _date(item.get("periodEnded"), "periodEnded", index)
        pdf_url = _pdf_url(item.get("attachment"), document_prefix, index)
        if pdf_url is None:
            continue
        announcements.append(
            ResultAnnouncement(
                reference=pdf_url.rsplit("/", 1)[-1].removesuffix(".pdf"),
                symbol=symbol,
                title=f"{kind} results for the period ended {period_end:%B %d, %Y}",
                posted_on=_date(item.get("postingDate"), "postingDate", index),
                period_end=period_end,
                pdf_url=pdf_url,
            )
        )
    return announcements


def report_announcements(
    symbol: str,
    years: Iterable[int],
    *,
    base_url: str,
    document_prefix: str,
    timeout_seconds: float,
    retries: int,
    transport: httpx.BaseTransport | None = None,
) -> list[ResultAnnouncement]:
    """The company's reports for the periods ending in ``years``, oldest posting first."""
    try:
        symbol = validate_symbol(symbol)
    except MarketDataError as exc:
        raise ReportListingError(exc.message) from exc
    url = f"{base_url.rstrip('/')}/api/stocks/reports/{symbol}"
    found: dict[str, ResultAnnouncement] = {}
    with http.client(
        accept="application/json", timeout_seconds=timeout_seconds, transport=transport
    ) as session:
        for year in sorted(set(years)):
            response = http.send(
                session,
                "GET",
                url,
                params={"year": year},
                retries=retries,
                error=ReportListingError,
                source_name="the report listing",
            )
            for announcement in parse_listing(
                response.content, symbol, document_prefix=document_prefix
            ):
                found.setdefault(announcement.pdf_url, announcement)
    return sorted(found.values(), key=lambda a: (a.posted_on, a.reference))
