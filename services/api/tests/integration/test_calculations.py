"""Calculation runs on verified facts from SYNTHETIC documents."""

from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from finura.calculations import service
from finura.calculations.engine import MetricStatus
from finura.calculations.models import CalculationRun, MetricValue
from finura.evidence.enums import EvidenceStatus
from finura.financials.enums import StatementScope, StatementType
from finura.financials.models import FinancialFact
from finura.financials.service import change_fact_status
from finura.ingestion import review
from finura.ingestion.models import CandidateStatus, IngestionJob
from tests.conftest import auth
from tests.fixtures.synthetic_reports import quarterly_report
from tests.integration.conftest import ACTOR, Pipeline

pytestmark = pytest.mark.integration

SCOPE = StatementScope.UNCONSOLIDATED


def _approve(pipeline: Pipeline, job: IngestionJob, statement: StatementType) -> int:
    approved = 0
    for candidate in pipeline.candidates(
        job, statement_type=statement, status=CandidateStatus.PENDING_REVIEW
    ):
        review.approve_candidate(
            pipeline.session, candidate.id, actor=ACTOR, note="test", acknowledge_warnings=True
        )
        approved += 1
    return approved


def _run(pipeline: Pipeline, scope: StatementScope = SCOPE) -> tuple[CalculationRun, bool]:
    return service.run_calculations(
        pipeline.session, company_symbol="SYNTH", scope=scope, actor=ACTOR
    )


def _value(
    run: CalculationRun, key: str, period_end: str, period_type: str | None = None
) -> MetricValue:
    (found,) = [
        v
        for v in run.values
        if v.metric_key == key
        and str(v.period_end) == period_end
        and (period_type is None or (v.period_type and v.period_type.value == period_type))
    ]
    return found


@pytest.fixture
def report(pipeline: Pipeline) -> IngestionJob:
    return pipeline.ingest(quarterly_report())


def test_unreviewed_candidates_are_never_used(pipeline: Pipeline, report: IngestionJob) -> None:
    run, _ = _run(pipeline)
    assert run.fact_count == 0
    assert run.computed_count == 0
    assert {v.status for v in run.values} == {MetricStatus.BLOCKED}


def test_balance_sheet_metrics_cite_the_approved_facts(
    pipeline: Pipeline, report: IngestionJob
) -> None:
    _approve(pipeline, report, StatementType.FINANCIAL_POSITION)
    run, created = _run(pipeline)
    assert created

    equity_ratio = _value(run, "equity_ratio", "2025-09-30")
    assert equity_ratio.status is MetricStatus.COMPUTED
    assert equity_ratio.value == Decimal("0.5200000000")  # 130,000 / 250,000
    approved = {
        str(f.id): f
        for f in pipeline.session.scalars(
            select(FinancialFact).where(FinancialFact.validation_status == EvidenceStatus.VERIFIED)
        )
    }
    for used in equity_ratio.inputs:
        (fact_id,) = used["fact_ids"]
        assert fact_id in approved
        assert used["pages"] == [2]
        assert Decimal(used["value"]) == approved[fact_id].normalized_value

    growth = _value(run, "total_assets_change_since_year_end", "2025-09-30")
    assert growth.value == Decimal("0.1111111111")  # 250,000 / 225,000 - 1

    net_debt = _value(run, "net_debt", "2025-09-30")
    assert net_debt.status is MetricStatus.BLOCKED
    assert "long_term_borrowings" in (net_debt.reason or "")


def test_average_balance_return_spans_the_balance_sheet_dates(
    pipeline: Pipeline, report: IngestionJob
) -> None:
    _approve(pipeline, report, StatementType.FINANCIAL_POSITION)
    _approve(pipeline, report, StatementType.PROFIT_OR_LOSS)
    run, _ = _run(pipeline)

    nine_months = [
        v
        for v in run.values
        if v.metric_key == "return_on_assets"
        and v.period_type is not None
        and v.period_type.value == "year_to_date"
        and str(v.period_end) == "2025-09-30"
    ]
    (roa,) = nine_months
    assert roa.value == Decimal("0.1010526316")  # 24,000 / average(225,000, 250,000)

    quarter = [
        v
        for v in run.values
        if v.metric_key == "return_on_assets"
        and v.period_type is not None
        and v.period_type.value == "quarter"
        and str(v.period_end) == "2025-09-30"
    ]
    assert quarter[0].status is MetricStatus.BLOCKED  # no balance sheet at 30 Jun 2025
    margin = _value(run, "gross_margin", "2025-09-30", "quarter")
    assert margin.value == Decimal("0.3750000000")  # 15,000 / 40,000


def test_same_inputs_return_the_stored_run(pipeline: Pipeline, report: IngestionJob) -> None:
    _approve(pipeline, report, StatementType.FINANCIAL_POSITION)
    first, created = _run(pipeline)
    second, created_again = _run(pipeline)
    assert created
    assert not created_again
    assert first.id == second.id

    _approve(pipeline, report, StatementType.PROFIT_OR_LOSS)
    third, created_third = _run(pipeline)
    assert created_third
    assert third.input_fingerprint != first.input_fingerprint


def test_facts_that_lose_verification_drop_out(pipeline: Pipeline, report: IngestionJob) -> None:
    _approve(pipeline, report, StatementType.FINANCIAL_POSITION)
    before, _ = _run(pipeline)
    fact = pipeline.session.scalars(
        select(FinancialFact).where(FinancialFact.concept == "total_assets")
    ).first()
    assert fact is not None
    change_fact_status(pipeline.session, fact.id, EvidenceStatus.STALE, reason="test", actor=ACTOR)
    after, created = _run(pipeline)
    assert created
    assert after.fact_count == before.fact_count - 1


def test_scopes_are_never_mixed(pipeline: Pipeline, report: IngestionJob) -> None:
    _approve(pipeline, report, StatementType.FINANCIAL_POSITION)
    consolidated, _ = _run(pipeline, StatementScope.CONSOLIDATED)
    assert consolidated.fact_count == 0
    assert consolidated.computed_count == 0


def test_calculation_api(client: TestClient, pipeline: Pipeline, report: IngestionJob) -> None:
    _approve(pipeline, report, StatementType.FINANCIAL_POSITION)
    url = "/api/v1/companies/SYNTH/calculation-runs"
    assert client.post(url, params={"scope": "unconsolidated"}).status_code == 401

    created = client.post(url, params={"scope": "unconsolidated"}, headers=auth("reviewer"))
    assert created.status_code == 201
    body = created.json()
    assert body["computed_count"] > 0
    again = client.post(url, params={"scope": "unconsolidated"}, headers=auth("ingestor"))
    assert again.status_code == 200
    assert again.json()["id"] == body["id"]

    fetched = client.get(f"/api/v1/calculation-runs/{body['id']}", headers=auth("reviewer"))
    assert fetched.json()["input_fingerprint"] == body["input_fingerprint"]

    definitions = client.get("/api/v1/metric-definitions")
    assert definitions.status_code == 200
    assert {"gross_margin", "net_debt", "revenue_growth_yoy"} <= {
        d["key"] for d in definitions.json()
    }


def test_latest_run_reports_whether_it_is_current(
    client: TestClient, pipeline: Pipeline, report: IngestionJob
) -> None:
    url = "/api/v1/companies/SYNTH/calculation-runs/latest"
    params = {"scope": "unconsolidated"}
    assert client.get(url, params=params).status_code == 401

    empty = client.get(url, params=params, headers=auth("reviewer")).json()
    assert empty == {"fact_count": 0, "latest_run": None, "latest_is_current": False}

    _approve(pipeline, report, StatementType.FINANCIAL_POSITION)
    run, _ = _run(pipeline)
    current = client.get(url, params=params, headers=auth("reviewer")).json()
    assert current["latest_run"]["id"] == str(run.id)
    assert current["latest_is_current"]
    assert current["fact_count"] == run.fact_count

    _approve(pipeline, report, StatementType.PROFIT_OR_LOSS)
    outdated = client.get(url, params=params, headers=auth("reviewer")).json()
    assert outdated["latest_run"]["id"] == str(run.id)  # reading never calculates
    assert not outdated["latest_is_current"]
    assert outdated["fact_count"] > run.fact_count
