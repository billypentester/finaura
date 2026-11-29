"""Sarmaaya's report listing against a MOCKED transport (no live calls)."""

import json
from datetime import date

import httpx
import pytest

from finura.reports.sarmaaya import ReportListingError, parse_listing, report_announcements

BASE = "https://listing.example"
PSX = "https://dps.psx.com.pk/download/document/"


def report(
    number: str, period: str, posted: str, kind: str = "QTR", **extra: object
) -> dict[str, object]:
    return {
        "symbol": "FFC",
        "periodEnded": f"{period}T00:00:00.000Z",
        "postingDate": f"{posted}T00:00:00.000Z",
        "year": int(period[:4]),
        "reportType": kind,
        "attachment": [
            f"https://dps.psx.com.pk/download/image/{number}-1.gif",
            f"{PSX}{number}.pdf",
        ],
        "summary": "{}",
        **extra,
    }


def payload(*reports: dict[str, object], success: bool = True) -> bytes:
    return json.dumps(
        {"success": success, "message": "Success", "response": list(reports)}
    ).encode()


def test_reports_become_announcements_of_the_psx_pdf() -> None:
    annual, quarter = parse_listing(
        payload(
            report("270829", "2025-12-31", "2026-02-23", "ANN"),
            report("252901", "2025-03-31", "2025-04-30"),
        ),
        "FFC",
        document_prefix=PSX,
    )
    assert annual.reference == "270829"
    assert annual.pdf_url == f"{PSX}270829.pdf"
    assert (annual.period_end, annual.posted_on) == (date(2025, 12, 31), date(2026, 2, 23))
    assert annual.title == "Annual results for the period ended December 31, 2025"
    assert quarter.title == "Quarterly results for the period ended March 31, 2025"


def test_a_report_without_a_psx_pdf_is_left_out() -> None:
    elsewhere = report(
        "1", "2025-03-31", "2025-04-30", attachment=["https://elsewhere.example/1.pdf"]
    )
    assert parse_listing(payload(elsewhere), "FFC", document_prefix=PSX) == []


@pytest.mark.parametrize(
    ("body", "message"),
    [
        (b"<html>", "invalid JSON"),
        (payload(success=False), "reported a failure"),
        (json.dumps({"success": True}).encode(), "no report list"),
        (payload(report("1", "2025-03-31", "2025-04-30", symbol="EFERT")), "is not FFC"),
        (payload(report("1", "2025-03-31", "2025-04-30", "SEMI")), "unknown report type"),
        (payload(report("1", "2025-13-31", "2025-04-30")), "invalid periodEnded"),
        (payload(report("1", "2025-03-31", "2025-04-30", attachment="x")), "not a list"),
    ],
)
def test_a_malformed_listing_fails_as_a_whole(body: bytes, message: str) -> None:
    with pytest.raises(ReportListingError, match=message):
        parse_listing(body, "FFC", document_prefix=PSX)


def test_each_year_is_listed_once_and_reports_are_merged_oldest_first() -> None:
    requested: list[str] = []
    by_year = {
        "2025": payload(report("270829", "2025-12-31", "2026-02-23", "ANN")),
        "2026": payload(
            report("276333", "2026-03-31", "2026-04-30"),
            report("270829", "2025-12-31", "2026-02-23", "ANN"),  # listed in both years
        ),
        "2024": payload(),
    }

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/stocks/reports/FFC"
        year = request.url.params["year"]
        requested.append(year)
        return httpx.Response(200, content=by_year[year])

    found = report_announcements(
        "ffc",
        [2026, 2024, 2025, 2025],
        base_url=BASE,
        document_prefix=PSX,
        timeout_seconds=5,
        retries=0,
        transport=httpx.MockTransport(handler),
    )
    assert requested == ["2024", "2025", "2026"]
    assert [a.reference for a in found] == ["270829", "276333"]


def test_an_unreachable_listing_says_so() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503)

    with pytest.raises(ReportListingError, match="the report listing answered HTTP 503"):
        report_announcements(
            "FFC",
            [2025],
            base_url=BASE,
            document_prefix=PSX,
            timeout_seconds=5,
            retries=0,
            transport=httpx.MockTransport(handler),
        )


def test_an_invalid_symbol_is_refused_before_any_request() -> None:
    with pytest.raises(ReportListingError, match="not a valid PSX symbol"):
        report_announcements(
            "FF C",
            [2025],
            base_url=BASE,
            document_prefix=PSX,
            timeout_seconds=5,
            retries=0,
            transport=httpx.MockTransport(lambda request: httpx.Response(500)),
        )
