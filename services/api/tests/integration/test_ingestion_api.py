"""Ingestion and review over HTTP, on SYNTHETIC PDFs for a fictional company."""

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from finura.api.deps import get_session
from finura.core.config import Settings
from finura.main import create_app
from tests.conftest import auth
from tests.factories import synthetic_company
from tests.fixtures.pdf_builder import build_pdf
from tests.fixtures.synthetic_reports import quarterly_report

pytestmark = pytest.mark.integration

FORM = {
    "company_symbol": "SYNTH",
    "document_type": "quarterly_report",
    "title": "SYNTHETIC quarterly report",
    "reporting_period_end": "2025-09-30",
}


@pytest.fixture
def report_pdf(tmp_path: Path) -> bytes:
    return build_pdf(quarterly_report(), tmp_path / "report.pdf").read_bytes()


@pytest.fixture
def api(client: TestClient, seeded_session: Session) -> TestClient:
    synthetic_company(seeded_session)
    return client


def _upload(
    client: TestClient,
    content: bytes,
    *,
    principal: str = "operator",
    filename: str = "report.pdf",
    **form: str,
) -> Any:
    return client.post(
        "/api/v1/documents",
        headers=auth(principal),
        data={**FORM, **form},
        files={"file": (filename, content, "application/pdf")},
    )


def _ingest(client: TestClient, content: bytes) -> dict[str, Any]:
    document = _upload(client, content).json()
    response = client.post(
        f"/api/v1/documents/{document['id']}/ingestion-jobs", headers=auth("operator")
    )
    assert response.status_code == 202
    assert response.json()["status"] == "queued"
    # TestClient runs the background task before returning.
    job: dict[str, Any] = client.get(
        f"/api/v1/ingestion-jobs/{response.json()['id']}", headers=auth("operator")
    ).json()
    return job


def _candidate(client: TestClient, job_id: str, concept: str, period_type: str) -> dict[str, Any]:
    items = client.get(
        f"/api/v1/ingestion-jobs/{job_id}/candidates",
        headers=auth("operator"),
        params={"concept": concept, "limit": 500},
    ).json()["items"]
    matches = [
        c for c in items if c["period_type"] == period_type and c["period_end"].startswith("2025")
    ]
    assert len(matches) == 1
    match: dict[str, Any] = matches[0]
    return match


# --- authentication and authorization ---------------------------------------


def test_protected_endpoints_require_a_token(api: TestClient) -> None:
    response = api.get("/api/v1/documents")
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"
    assert response.json()["error"]["code"] == "unauthenticated"


def test_invalid_token_is_rejected(api: TestClient) -> None:
    response = api.get("/api/v1/documents", headers={"Authorization": "Bearer nope"})
    assert response.status_code == 401


def test_reviewers_cannot_register_documents(api: TestClient, report_pdf: bytes) -> None:
    response = _upload(api, report_pdf, principal="reviewer")
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden"


def test_ingestors_cannot_approve(api: TestClient, report_pdf: bytes) -> None:
    job = _ingest(api, report_pdf)
    candidate = _candidate(api, job["id"], "revenue", "quarter")
    response = api.post(
        f"/api/v1/candidate-facts/{candidate['id']}/approve",
        headers=auth("ingestor"),
        json={"note": "ok"},
    )
    assert response.status_code == 403


def test_me_reports_the_principal_and_roles(api: TestClient) -> None:
    assert api.get("/api/v1/me").status_code == 401
    assert api.get("/api/v1/me", headers={"Authorization": "Bearer nope"}).status_code == 401
    assert api.get("/api/v1/me", headers=auth("operator")).json() == {
        "name": "operator",
        "roles": ["ingest", "review"],
    }
    assert api.get("/api/v1/me", headers=auth("reviewer")).json()["roles"] == ["review"]


def test_public_reference_endpoints_stay_public(api: TestClient) -> None:
    assert api.get("/api/v1/companies/FFC").status_code == 200


# --- registration -----------------------------------------------------------


def test_register_document(api: TestClient, report_pdf: bytes) -> None:
    response = _upload(api, report_pdf, usage_restrictions="personal research only")
    assert response.status_code == 201
    body = response.json()
    assert body["page_count"] == 4
    assert body["original_filename"] == "report.pdf"
    assert body["registered_by"] == "api:operator"
    assert body["usage_restrictions"] == "personal research only"
    assert body["publication_date"] is None
    assert body["reporting_period_end"] == "2025-09-30"
    listed = api.get("/api/v1/documents", headers=auth("ingestor"), params={"company": "SYNTH"})
    assert [d["id"] for d in listed.json()["items"]] == [body["id"]]


def test_filename_path_components_are_dropped(api: TestClient, report_pdf: bytes) -> None:
    body = _upload(api, report_pdf, filename="../../etc/report.pdf").json()
    assert body["original_filename"] == "report.pdf"


def test_duplicate_upload_is_a_conflict(api: TestClient, report_pdf: bytes) -> None:
    first = _upload(api, report_pdf).json()
    response = _upload(api, report_pdf)
    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "duplicate_document"
    assert first["id"] in error["message"]


def test_non_pdf_is_unsupported(api: TestClient) -> None:
    response = _upload(api, b"just some text", filename="report.pdf")
    assert response.status_code == 415


def test_corrupt_pdf_is_rejected(api: TestClient) -> None:
    response = _upload(api, b"%PDF-1.4\ngarbage\n")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "malformed_pdf"


def test_restricted_source_is_forbidden(api: TestClient, report_pdf: bytes) -> None:
    response = _upload(api, report_pdf, source_code="psx_data_portal")
    assert response.status_code == 403
    assert "restricted" in response.json()["error"]["message"]


def test_unknown_company_is_not_found(api: TestClient, report_pdf: bytes) -> None:
    assert _upload(api, report_pdf, company_symbol="NOPE").status_code == 404


@pytest.fixture
def small_limit_client(seeded_session: Session, test_settings: Settings) -> Iterator[TestClient]:
    app = create_app(test_settings.model_copy(update={"max_upload_bytes": 2048}))

    def _session() -> Iterator[Session]:
        yield seeded_session

    app.dependency_overrides[get_session] = _session
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client


def test_oversized_upload_is_rejected(small_limit_client: TestClient) -> None:
    response = _upload(small_limit_client, b"%PDF-" + b"x" * 200_000)
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "payload_too_large"


def test_oversized_upload_without_content_length_is_rejected(
    small_limit_client: TestClient,
) -> None:
    def chunks() -> Iterator[bytes]:
        for _ in range(100):
            yield b"x" * 4096

    response = small_limit_client.post(
        "/api/v1/documents",
        headers={**auth("operator"), "Content-Type": "multipart/form-data; boundary=b"},
        content=chunks(),
    )
    assert response.status_code == 413


# --- jobs, candidates, review -----------------------------------------------


def test_full_ingestion_and_review_flow(api: TestClient, report_pdf: bytes) -> None:
    job = _ingest(api, report_pdf)
    assert job["status"] == "succeeded"
    assert job["page_count"] == 4
    assert job["candidates"]["pending_review"] > 0
    # The two values of the company-specific "Investment in Synthetic Subsidiary Limited".
    assert job["candidates"]["blocked"] == 2
    assert {r["status"] for r in job["reconciliations"]} == {"passed"}

    revenue = _candidate(api, job["id"], "revenue", "quarter")
    assert revenue["page_number"] == 3
    page = api.get(
        f"/api/v1/documents/{job['document_id']}/pages/3", headers=auth("reviewer")
    ).json()
    assert "Turnover - net" in page["text"]
    assert page["statement_type"] == "profit_or_loss"

    approved = api.post(
        f"/api/v1/candidate-facts/{revenue['id']}/approve",
        headers=auth("reviewer"),
        json={"note": "matches page 3"},
    )
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"
    assert approved.json()["review_events"][0]["actor"] == "api:reviewer"

    facts = api.get(
        "/api/v1/companies/SYNTH/facts", headers=auth("reviewer"), params={"concept": "revenue"}
    ).json()
    assert facts["total"] == 1
    fact = facts["items"][0]
    assert fact["id"] == approved.json()["approved_fact_id"]
    assert (fact["normalized_value"], fact["page_number"]) == ("40000000", 3)
    assert fact["validation_status"] == "verified"


def test_blocked_candidate_approval_is_a_conflict(api: TestClient, report_pdf: bytes) -> None:
    job = _ingest(api, report_pdf)
    blocked = api.get(
        f"/api/v1/ingestion-jobs/{job['id']}/candidates",
        headers=auth("operator"),
        params={"status": "blocked"},
    ).json()["items"][0]
    response = api.post(
        f"/api/v1/candidate-facts/{blocked['id']}/approve",
        headers=auth("reviewer"),
        json={"note": "ok", "acknowledge_warnings": True},
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "invalid_state_transition"


def test_rejection_requires_a_reason(api: TestClient, report_pdf: bytes) -> None:
    job = _ingest(api, report_pdf)
    candidate = _candidate(api, job["id"], "gross_profit", "quarter")
    empty = api.post(
        f"/api/v1/candidate-facts/{candidate['id']}/reject",
        headers=auth("reviewer"),
        json={"reason": "   "},
    )
    assert empty.status_code == 422
    rejected = api.post(
        f"/api/v1/candidate-facts/{candidate['id']}/reject",
        headers=auth("reviewer"),
        json={"reason": "wrong column"},
    )
    assert rejected.json()["status"] == "rejected"
    detail = api.get(f"/api/v1/candidate-facts/{candidate['id']}", headers=auth("reviewer"))
    assert detail.json()["review_events"][0]["note"] == "wrong column"


def test_second_extraction_of_a_document_is_a_conflict(api: TestClient, report_pdf: bytes) -> None:
    job = _ingest(api, report_pdf)
    response = api.post(
        f"/api/v1/documents/{job['document_id']}/ingestion-jobs", headers=auth("operator")
    )
    assert response.status_code == 409


def test_document_jobs_are_listed_newest_first_with_counts(
    api: TestClient, report_pdf: bytes
) -> None:
    first = _ingest(api, report_pdf)
    url = f"/api/v1/documents/{first['document_id']}/ingestion-jobs"
    second = api.post(url, params={"reextract": True}, headers=auth("operator")).json()

    jobs = api.get(url, headers=auth("reviewer")).json()
    assert [j["id"] for j in jobs] == [second["id"], first["id"]]
    assert jobs[0]["candidates"]["pending_review"] > 0
    # Undecided candidates of the earlier job were superseded by the re-extraction.
    assert jobs[1]["candidates"]["pending_review"] == 0
    assert jobs[1]["candidates"]["superseded"] > 0

    assert api.get(url).status_code == 401
    missing = "/api/v1/documents/00000000-0000-0000-0000-000000000000/ingestion-jobs"
    assert api.get(missing, headers=auth("reviewer")).status_code == 404


def test_facts_endpoint_only_returns_approved_facts(api: TestClient, report_pdf: bytes) -> None:
    _ingest(api, report_pdf)
    facts = api.get("/api/v1/companies/SYNTH/facts", headers=auth("reviewer")).json()
    assert facts["total"] == 0
