"""Batch review over HTTP on SYNTHETIC documents."""

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.conftest import auth
from tests.factories import synthetic_company
from tests.fixtures.pdf_builder import build_pdf
from tests.fixtures.synthetic_reports import quarterly_report

pytestmark = pytest.mark.integration

PREVIEW = {
    "company_symbol": "SYNTH",
    "decision": "approve",
    "filters": {"statement_type": "financial_position"},
}


@pytest.fixture
def api(client: TestClient, seeded_session: Session, tmp_path: Path) -> TestClient:
    synthetic_company(seeded_session)
    pdf = build_pdf(quarterly_report(), tmp_path / "report.pdf").read_bytes()
    document = client.post(
        "/api/v1/documents",
        headers=auth("operator"),
        data={"company_symbol": "SYNTH", "document_type": "quarterly_report", "title": "SYNTHETIC"},
        files={"file": ("report.pdf", pdf, "application/pdf")},
    ).json()
    client.post(f"/api/v1/documents/{document['id']}/ingestion-jobs", headers=auth("operator"))
    return client


def _preview(api: TestClient, principal: str = "reviewer", **overrides: Any) -> Any:
    return api.post(
        "/api/v1/review-batches", headers=auth(principal), json={**PREVIEW, **overrides}
    )


def test_batch_review_requires_the_review_role(api: TestClient) -> None:
    assert api.post("/api/v1/review-batches", json=PREVIEW).status_code == 401
    assert _preview(api, principal="ingestor").status_code == 403


def test_preview_then_apply(api: TestClient) -> None:
    preview = _preview(api)
    assert preview.status_code == 201
    batch = preview.json()
    assert batch["status"] == "previewed"
    assert batch["item_count"] == len(batch["items"]) == 18
    assert {item["status"] for item in batch["items"]} == {"pending_review"}
    assert all(item["issue_codes"] == [] for item in batch["items"])

    wrong = api.post(
        f"/api/v1/review-batches/{batch['id']}/apply",
        headers=auth("reviewer"),
        json={"note": "ok", "confirm_item_count": 17},
    )
    assert wrong.status_code == 422

    applied = api.post(
        f"/api/v1/review-batches/{batch['id']}/apply",
        headers=auth("reviewer"),
        json={"note": "checked against page 2", "confirm_item_count": 18},
    )
    assert applied.status_code == 200
    assert applied.json()["status"] == "applied"
    assert {item["status"] for item in applied.json()["items"]} == {"approved"}

    again = api.post(
        f"/api/v1/review-batches/{batch['id']}/apply",
        headers=auth("reviewer"),
        json={"note": "checked against page 2", "confirm_item_count": 18},
    )
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "batch_closed"

    audit = api.get(f"/api/v1/review-batches/{batch['id']}/audit", headers=auth("reviewer"))
    entries = audit.json()
    assert len(entries) == 18
    assert {e["actor"] for e in entries} == {"api:reviewer"}
    assert all(e["evidence"]["approved_fact_id"] for e in entries)

    facts = api.get("/api/v1/companies/SYNTH/facts", headers=auth("reviewer")).json()
    assert facts["total"] == 18


def test_another_reviewer_cannot_apply_a_preview(api: TestClient) -> None:
    batch = _preview(api).json()
    response = api.post(
        f"/api/v1/review-batches/{batch['id']}/apply",
        headers=auth("operator"),
        json={"note": "ok", "confirm_item_count": batch["item_count"]},
    )
    assert response.status_code == 403


def test_empty_batch_is_a_validation_error(api: TestClient) -> None:
    response = _preview(api, filters={"period_end": "2001-01-01"})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "empty_batch"


def test_unknown_filter_is_rejected(api: TestClient) -> None:
    response = _preview(api, filters={"status": "blocked"})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"


def test_cancel(api: TestClient) -> None:
    batch = _preview(api).json()
    cancelled = api.post(f"/api/v1/review-batches/{batch['id']}/cancel", headers=auth("reviewer"))
    assert cancelled.json()["status"] == "cancelled"
    assert api.get("/api/v1/companies/SYNTH/facts", headers=auth("reviewer")).json()["total"] == 0
