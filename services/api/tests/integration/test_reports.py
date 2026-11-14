"""Finding and fetching results reports, with a MOCKED PSX server and SYNTHETIC PDFs."""

from datetime import date
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from finura.api.v1 import reports as reports_api
from finura.evidence.models import DocumentOrigin, DocumentType, SourceDocument
from finura.ingestion import service as ingestion
from finura.ingestion.models import JobStatus
from finura.reports import service
from finura.reports.market_database import ResultAnnouncement
from finura.reports.service import FetchOutcome
from finura.sources import http
from tests.fixtures.pdf_builder import Document, Page
from tests.fixtures.synthetic_reports import FINANCIAL_POSITION, quarterly_report
from tests.integration.conftest import ACTOR, Pipeline

pytestmark = pytest.mark.integration

PREFIX = "https://dps.psx.com.pk/download/document/"


def _announcement(
    reference: str, period_end: date | None = date(2025, 9, 30)
) -> ResultAnnouncement:
    return ResultAnnouncement(
        reference=reference,
        symbol="SYNTH",
        title="Financial Results for the Nine Months Ended September 30, 2025",
        posted_on=date(2025, 10, 28),
        period_end=period_end,
        pdf_url=f"{PREFIX}{reference}.pdf",
    )


def _server(files: dict[str, bytes]) -> tuple[httpx.MockTransport, list[str]]:
    requested: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        requested.append(str(request.url))
        content = files.get(str(request.url))
        if content is None:
            return httpx.Response(404)
        return httpx.Response(200, content=content, headers={"Content-Type": "application/pdf"})

    return httpx.MockTransport(handle), requested


def _fetch(
    pipeline: Pipeline, announcements: list[ResultAnnouncement], transport: httpx.MockTransport
) -> list[service.FetchedReport]:
    return service.fetch_new(
        pipeline.sessions,
        "SYNTH",
        announcements,
        settings=pipeline.settings,
        actor=ACTOR,
        transport=transport,
    )


@pytest.fixture
def report_pdf(pipeline: Pipeline) -> bytes:
    return pipeline.pdf(quarterly_report()).read_bytes()


def test_fetch_registers_a_retrieved_document_with_its_provenance(
    pipeline: Pipeline, report_pdf: bytes
) -> None:
    announcement = _announcement("900001")
    transport, _ = _server({announcement.pdf_url: report_pdf})

    (fetched,) = _fetch(pipeline, [announcement], transport)

    assert fetched.outcome is FetchOutcome.REGISTERED
    assert fetched.document_id is not None
    assert fetched.job_id is not None
    document = pipeline.session.get_one(SourceDocument, fetched.document_id)
    assert document.origin is DocumentOrigin.RETRIEVED
    assert document.document_type is DocumentType.FINANCIAL_RESULTS_ANNOUNCEMENT
    assert document.source_url == announcement.pdf_url
    assert document.publication_date == date(2025, 10, 28)
    assert document.reporting_period_end == date(2025, 9, 30)
    assert document.title.endswith("(PSX announcement 900001)")
    assert document.registered_by == ACTOR
    assert "PSX terms restrict automated use" in (document.usage_restrictions or "")

    ingestion.run_job(pipeline.sessions, fetched.job_id, settings=pipeline.settings)
    job = ingestion.get_job(pipeline.session, fetched.job_id)
    pipeline.session.refresh(job)
    assert job.status in (JobStatus.SUCCEEDED, JobStatus.SUCCEEDED_WITH_WARNINGS)
    assert job.candidate_count > 0


def test_a_stored_report_is_neither_downloaded_nor_registered_again(
    pipeline: Pipeline, report_pdf: bytes
) -> None:
    announcement = _announcement("900001")
    transport, requested = _server({announcement.pdf_url: report_pdf})
    (first,) = _fetch(pipeline, [announcement], transport)

    (found,) = service.discover(pipeline.session, "SYNTH", [announcement])
    assert found.document_id == first.document_id
    assert _fetch(pipeline, [announcement], transport) == []
    assert requested == [announcement.pdf_url]


def test_a_report_for_a_period_already_on_file_counts_as_stored(pipeline: Pipeline) -> None:
    # The owner uploaded this period's report; the PSX copy is the same evidence.
    uploaded = pipeline.register(pipeline.pdf(quarterly_report()))
    uploaded.reporting_period_end = date(2025, 9, 30)
    pipeline.session.flush()
    transport, requested = _server({})

    (found,) = service.discover(pipeline.session, "SYNTH", [_announcement("900001")])
    assert found.document_id == uploaded.id
    assert _fetch(pipeline, [_announcement("900001")], transport) == []
    assert requested == []


def test_the_same_file_under_another_link_is_reported_as_a_duplicate(
    pipeline: Pipeline, report_pdf: bytes
) -> None:
    first, second = _announcement("900001", None), _announcement("900002", None)
    transport, _ = _server({first.pdf_url: report_pdf, second.pdf_url: report_pdf})

    registered, duplicate = _fetch(pipeline, [first, second], transport)

    assert registered.outcome is FetchOutcome.REGISTERED
    assert duplicate.outcome is FetchOutcome.DUPLICATE
    assert duplicate.document_id == registered.document_id


def test_failures_are_reported_per_report_and_do_not_stop_the_others(
    pipeline: Pipeline, report_pdf: bytes
) -> None:
    missing = _announcement("900001", date(2025, 3, 31))
    elsewhere = ResultAnnouncement(
        reference="900002",
        symbol="SYNTH",
        title="Financial Results",
        posted_on=date(2025, 7, 1),
        period_end=date(2025, 6, 30),
        pdf_url="https://example.invalid/900002.pdf",
    )
    not_a_pdf = _announcement("900003", date(2024, 12, 31))
    good = _announcement("900004")
    transport, requested = _server(
        {not_a_pdf.pdf_url: b"<html>not found</html>", good.pdf_url: report_pdf}
    )

    results = _fetch(pipeline, [missing, elsewhere, not_a_pdf, good], transport)

    assert [r.outcome for r in results] == [
        FetchOutcome.FAILED,
        FetchOutcome.FAILED,
        FetchOutcome.FAILED,
        FetchOutcome.REGISTERED,
    ]
    assert results[0].message == "PSX answered HTTP 404"
    assert results[1].message is not None
    assert PREFIX in results[1].message
    assert results[2].message == "only PDF documents can be registered"
    assert elsewhere.pdf_url not in requested  # never contacted


def test_documents_of_another_company_do_not_count_as_stored(pipeline: Pipeline) -> None:
    other = pipeline.register(
        pipeline.pdf(Document(pages=(Page(statements=(FINANCIAL_POSITION,)),))),
        company="FFC",
    )
    other.reporting_period_end = date(2025, 9, 30)
    pipeline.session.flush()
    (found,) = service.discover(pipeline.session, "SYNTH", [_announcement("900001")])
    assert found.document_id is None


# --- API --------------------------------------------------------------------------------


def test_api_without_a_market_database_says_so(client: TestClient, pipeline: Pipeline) -> None:
    response = client.get("/api/v1/companies/SYNTH/reports")
    assert response.status_code == 502
    error = response.json()["error"]
    assert error["code"] == "market_database_unavailable"
    assert "FINURA_MARKET_DATABASE_URL" in error["message"]


def test_api_lists_and_fetches_reports(
    client: TestClient,
    pipeline: Pipeline,
    report_pdf: bytes,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    announcement = _announcement("900001")
    monkeypatch.setattr(
        reports_api, "company_result_announcements", lambda settings, symbol: [announcement]
    )
    real_get = http.get
    transport, _ = _server({announcement.pdf_url: report_pdf})

    def from_psx(url: str, **kwargs: Any) -> httpx.Response:
        return real_get(url, **{**kwargs, "transport": transport})

    monkeypatch.setattr(http, "get", from_psx)

    listed = client.get("/api/v1/companies/synth/reports").json()
    assert listed["symbol"] == "SYNTH"
    assert [(i["announcement"]["reference"], i["document_id"]) for i in listed["items"]] == [
        ("900001", None)
    ]

    (fetched,) = client.post("/api/v1/companies/SYNTH/reports/fetch").json()["items"]
    assert fetched["outcome"] == "registered"
    # TestClient runs the queued extraction before returning.
    job = client.get(f"/api/v1/ingestion-jobs/{fetched['job_id']}").json()
    assert job["status"] in ("succeeded", "succeeded_with_warnings")

    (stored,) = client.get("/api/v1/companies/SYNTH/reports").json()["items"]
    assert stored["document_id"] == fetched["document_id"]
    assert client.post("/api/v1/companies/SYNTH/reports/fetch").json()["items"] == []
