"""PSX's financials-site listing against a MOCKED transport (no live calls)."""

import json
from datetime import date
from urllib.parse import parse_qs

import httpx
import pytest

from finura.reports.psx_financials import (
    FinancialsListingError,
    parse_listing,
    report_announcements,
)

PSX = "https://dps.psx.com.pk/download/document/"


def filing(report_id: str, kind: str, period: str, posted: str) -> dict[str, str]:
    link = f'<a target="_blank" href="lib/DownloadPDF.php?id={report_id}">{kind}</a>'
    return {"Reports": link, "period_ended": period, "posting_date": posted}


def body(*filings: dict[str, str]) -> bytes:
    return json.dumps(list(filings)).encode()


LISTING = body(
    filing("FFC-ANNUAL-2013", "Annual", "2013", "2018-12-27"),  # an old text id
    filing("206922", "Quarterly", "2023-03-31", "2023-04-27"),
    filing("227020", "Annual", "2023", "2024-03-05"),
    filing("135670", "Annual", "2019", "2019-10-02"),
)


def test_filings_become_announcements_of_the_psx_document() -> None:
    quarter, annual, older = parse_listing(LISTING, "FFC", year_end_month=12, document_prefix=PSX)
    assert (quarter.reference, quarter.pdf_url) == ("206922", f"{PSX}206922.pdf")
    assert (quarter.period_end, quarter.posted_on) == (date(2023, 3, 31), date(2023, 4, 27))
    assert quarter.title == "Quarterly results for the period ended March 31, 2023"
    # An annual filing gives only its year: the period ends at the fiscal year end.
    assert annual.period_end == date(2023, 12, 31)
    assert annual.title == "Annual results for the period ended December 31, 2023"
    assert older.reference == "135670"


def test_a_june_company_s_annual_filing_ends_in_june() -> None:
    *_, annual = parse_listing(LISTING, "OGDC", year_end_month=6, document_prefix=PSX)
    assert annual.period_end == date(2019, 6, 30)


def test_quarterly_only_leaves_out_annual_reports() -> None:
    found = parse_listing(
        LISTING, "FFC", year_end_month=12, document_prefix=PSX, kinds=frozenset({"Quarterly"})
    )
    assert [a.reference for a in found] == ["206922"]


@pytest.mark.parametrize(
    ("listing", "message"),
    [
        (b"<html>", "invalid JSON"),
        (json.dumps({"a": 1}).encode(), "no report list"),
        (body(filing("1", "Quarterly", "2023-13-31", "2023-04-27")), "invalid period end"),
        (body(filing("1", "Quarterly", "2023-03-31", "soon")), "invalid posting date"),
    ],
)
def test_a_malformed_listing_fails_as_a_whole(listing: bytes, message: str) -> None:
    with pytest.raises(FinancialsListingError, match=message):
        parse_listing(listing, "FFC", year_end_month=12, document_prefix=PSX)


def test_one_form_post_lists_every_year_and_years_are_filtered() -> None:
    sent: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(200, content=LISTING, headers={"Content-Type": "text/html"})

    found = report_announcements(
        "ffc",
        [2023],
        year_end_month=12,
        base_url="https://financials.example/",
        document_prefix=PSX,
        timeout_seconds=5,
        retries=0,
        transport=httpx.MockTransport(handler),
    )
    assert [a.reference for a in found] == ["206922", "227020"]
    (request,) = sent
    assert (request.method, str(request.url)) == (
        "POST",
        "https://financials.example/annQtrStmts.php",
    )
    assert parse_qs(request.content.decode()) == {"name": ["get_comp_data"], "smbCode": ["FFC"]}


def test_an_unreachable_listing_says_so() -> None:
    with pytest.raises(FinancialsListingError, match="PSX's financials site answered HTTP 503"):
        report_announcements(
            "FFC",
            [2023],
            year_end_month=12,
            base_url="https://financials.example",
            document_prefix=PSX,
            timeout_seconds=5,
            retries=0,
            transport=httpx.MockTransport(lambda _: httpx.Response(503)),
        )
