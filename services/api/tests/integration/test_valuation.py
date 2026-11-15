"""Valuation runs on a SYNTHETIC report and a stored price (no live calls)."""

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from finura.companies.models import Company
from finura.financials.enums import StatementScope
from finura.ingestion import review
from finura.ingestion.models import CandidateStatus, IngestionJob
from finura.market.models import MarketPrice
from finura.sources import sarmaaya
from finura.sources.models import Source
from finura.valuation import service
from finura.valuation.models import ValuationRun
from tests.fixtures.synthetic_reports import quarterly_report
from tests.integration.conftest import ACTOR, Pipeline

pytestmark = pytest.mark.integration

SCOPE = StatementScope.UNCONSOLIDATED


def _company(pipeline: Pipeline) -> Company:
    found = pipeline.session.scalar(select(Company).where(Company.symbol == "SYNTH"))
    assert found is not None
    return found


def _price(pipeline: Pipeline, day: date, price: str) -> None:
    source = pipeline.session.scalar(select(Source).where(Source.code == sarmaaya.SOURCE_CODE))
    assert source is not None
    pipeline.session.add(
        MarketPrice(
            company_id=_company(pipeline).id,
            source_id=source.id,
            trade_date=day,
            price=Decimal(price),
            currency="PKR",
            is_final=True,
            retrieved_at=datetime(2025, 11, 15, tzinfo=UTC),
            source_url="https://prices.example/SYNTH",
            raw={},
        )
    )
    pipeline.session.flush()


@pytest.fixture
def report(pipeline: Pipeline) -> IngestionJob:
    """The synthetic report's statements, all verified, and a face value of 10."""
    job = pipeline.ingest(quarterly_report())
    for candidate in pipeline.candidates(job, status=CandidateStatus.PENDING_REVIEW):
        review.approve_candidate(
            pipeline.session, candidate.id, actor=ACTOR, note="test", acknowledge_warnings=True
        )
    _company(pipeline).face_value = Decimal(10)
    return job


def _results(run: ValuationRun) -> dict[str, dict[str, Any]]:
    return {r["key"]: r for r in run.results}


@pytest.mark.usefixtures("report")
def test_a_run_values_the_company_at_its_latest_final_price(pipeline: Pipeline) -> None:
    _price(pipeline, date(2025, 11, 13), "250")
    _price(pipeline, date(2025, 11, 14), "260")
    run, created = service.run_valuation(
        pipeline.session, company_symbol="SYNTH", scope=SCOPE, actor=ACTOR
    )
    assert created
    assert (run.price_date, run.price, run.price_source) == (
        date(2025, 11, 14),
        Decimal(260),
        sarmaaya.SOURCE_CODE,
    )
    results = _results(run)
    # 130,000 thousand of equity over 1,000,000 shares (share capital 10,000 thousand / 10).
    assert results["price_to_book"]["value"] == "2.0000000000"
    assert results["market_capitalisation"]["value"] == "260000000"
    assert results["price_to_book"]["provisional"] is False
    assert {i["concept"] for i in results["price_to_book"]["inputs"]} == {
        "total_equity",
        "share_capital",
    }
    assert results["ev_to_ebitda"]["status"] == "blocked"
    assert run.computed_count + run.blocked_count == len(results)

    again, created = service.run_valuation(
        pipeline.session, company_symbol="SYNTH", scope=SCOPE, actor=ACTOR
    )
    assert (again.id, created) == (run.id, False)
    assert service.valuation_status(
        pipeline.session, company_symbol="SYNTH", scope=SCOPE
    ).latest_is_current

    # A new final price makes the stored run out of date.
    _price(pipeline, date(2025, 11, 17), "270")
    assert not service.valuation_status(
        pipeline.session, company_symbol="SYNTH", scope=SCOPE
    ).latest_is_current


@pytest.mark.usefixtures("report")
def test_valuation_api(client: TestClient, pipeline: Pipeline) -> None:
    url = "/api/v1/companies/SYNTH/valuation-runs"
    params = {"scope": SCOPE.value}
    missing = client.post(url, params=params)
    assert missing.status_code == 422
    assert "no final share price" in missing.json()["error"]["message"]

    _price(pipeline, date(2025, 11, 14), "260")
    created = client.post(url, params=params)
    assert created.status_code == 201
    body = created.json()
    assert body["valuation_version"].startswith("val-")
    assert {r["key"] for r in body["results"]} >= {"price_to_book", "dividend_yield_trailing"}
    assert client.post(url, params=params).status_code == 200

    latest = client.get(f"{url}/latest", params=params).json()
    assert (latest["latest_run"]["id"], latest["latest_is_current"]) == (body["id"], True)
