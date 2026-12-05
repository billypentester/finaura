"""Automatic approval by corroboration, on SYNTHETIC documents of a fictional company."""

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from finura.core.errors import ConflictError
from finura.db.base import utc_now
from finura.financials.enums import FactUnit, PeriodType, StatementScope, StatementType
from finura.financials.models import FactVerificationEvent, FinancialFact
from finura.ingestion import auto_approval, review
from finura.ingestion.auto_approval import POLICY_ACTOR, FindingCode
from finura.ingestion.models import (
    CandidateFact,
    CandidateReviewEvent,
    CandidateStatus,
    IngestionJob,
    JobStatus,
)
from finura.observations.models import ExternalObservation
from finura.sources.models import Source
from tests.factories import synthetic_company
from tests.fixtures.pdf_builder import Document, GroupHeader, Page, Row, Statement
from tests.fixtures.synthetic_reports import FINANCIAL_POSITION, quarterly_report
from tests.integration.conftest import ACTOR, Pipeline

pytestmark = pytest.mark.integration

BALANCE_SHEET_ITEMS = 18  # 9 mapped rows x 2 dates, in each of the two reports

# Six months to 30 June, consistent with the nine-month report: H1 + Q3 = 9M.
HALF_YEAR = Statement(
    title="Condensed Interim Unconsolidated Statement of Profit or Loss (Unaudited)",
    group_headers=(
        GroupHeader("Quarter ended June 30,", 0, 1),
        GroupHeader("Six months ended June 30,", 2, 3),
    ),
    column_headers=(("2025",), ("2024",), ("2025",), ("2024",)),
    rows=(
        Row("Turnover - net", ("41,000", "33,000", "80,000", "65,000")),
        Row("Cost of sales", ("(26,000)", "(21,000)", "(50,000)", "(42,000)")),
        Row("Gross profit", ("15,000", "12,000", "30,000", "23,000")),
    ),
)


def _balance_sheet_report(statement: Statement = FINANCIAL_POSITION) -> Document:
    """Another report repeating the balance sheet (as a later report's comparatives do)."""
    return Document(pages=(Page(statements=(statement,)),))


def _count(session: Session, model: type[object], **filters: object) -> int:
    statement = select(func.count()).select_from(model)
    for name, value in filters.items():
        statement = statement.where(getattr(model, name) == value)
    return session.scalar(statement) or 0


def _run(pipeline: Pipeline, *, apply: bool) -> auto_approval.AutoApprovalRun:
    company = synthetic_company(pipeline.session)
    return auto_approval.run(pipeline.session, company.id, triggered_by=ACTOR, apply=apply)


def _statuses(pipeline: Pipeline, *jobs: IngestionJob) -> dict[object, CandidateStatus]:
    pipeline.session.expire_all()
    return {c.id: c.status for job in jobs for c in pipeline.candidates(job)}


@pytest.fixture
def reports(pipeline: Pipeline) -> tuple[IngestionJob, IngestionJob]:
    return pipeline.ingest(quarterly_report()), pipeline.ingest(_balance_sheet_report())


def test_preview_approves_nothing(
    pipeline: Pipeline, reports: tuple[IngestionJob, IngestionJob]
) -> None:
    before = _statuses(pipeline, *reports)
    result = _run(pipeline, apply=False)
    assert len(result.approvable) == 2 * BALANCE_SHEET_ITEMS
    assert {e.candidate.statement_type for e in result.approvable} == {
        StatementType.FINANCIAL_POSITION
    }
    assert _statuses(pipeline, *reports) == before
    assert _count(pipeline.session, FinancialFact) == 0
    assert _count(pipeline.session, CandidateReviewEvent) == 0


def test_apply_approves_corroborated_values_through_the_review_path(
    pipeline: Pipeline, reports: tuple[IngestionJob, IngestionJob]
) -> None:
    quarterly, repeat = reports
    result = _run(pipeline, apply=True)
    approved = {e.candidate.id for e in result.approvable}
    assert len(approved) == 2 * BALANCE_SHEET_ITEMS

    statuses = _statuses(pipeline, quarterly, repeat)
    assert {statuses[i] for i in approved} == {CandidateStatus.APPROVED}
    # Values no other document states stay with a person.
    assert CandidateStatus.PENDING_REVIEW in {s for i, s in statuses.items() if i not in approved}
    assert _count(pipeline.session, FinancialFact) == len(approved)

    candidate = pipeline.candidate(
        quarterly,
        "total_assets",
        PeriodType.INSTANT,
        statement_type=StatementType.FINANCIAL_POSITION,
    )
    assert candidate.reviewed_by == POLICY_ACTOR
    assert candidate.review_note is not None
    assert "policy corroboration-v5 (run by test:reviewer)" in candidate.review_note
    assert "the same value in 'SYNTHETIC " in candidate.review_note
    (event,) = candidate.review_events
    assert (event.actor, event.batch_id) == (POLICY_ACTOR, None)
    assert event.evidence is not None
    assert event.evidence["approved_fact_id"] == str(candidate.approved_fact_id)
    assert event.evidence["original_value"] == "250,000"

    fact = pipeline.session.get_one(FinancialFact, candidate.approved_fact_id)
    assert [e.actor for e in fact.verification_events] == [POLICY_ACTOR, POLICY_ACTOR]
    assert candidate.review_note in fact.verification_events[-1].reason


def test_a_second_run_approves_nothing_new(
    pipeline: Pipeline, reports: tuple[IngestionJob, IngestionJob]
) -> None:
    first = _run(pipeline, apply=True)
    events = _count(pipeline.session, CandidateReviewEvent)
    second = _run(pipeline, apply=True)
    assert first.approvable
    assert second.approvable == []
    assert _count(pipeline.session, FinancialFact) == len(first.approvable)
    assert _count(pipeline.session, CandidateReviewEvent) == events


def test_a_failure_rolls_back_the_whole_run(
    pipeline: Pipeline,
    reports: tuple[IngestionJob, IngestionJob],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real = review.approve_candidate
    calls = {"n": 0}

    def flaky(*args: object, **kwargs: object) -> CandidateFact:
        calls["n"] += 1
        if calls["n"] == 5:
            raise ConflictError("simulated failure while recording a fact")
        return real(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(review, "approve_candidate", flaky)
    before = _statuses(pipeline, *reports)

    # The CLI/ingestion transaction is emulated by the savepoint.
    with pytest.raises(ConflictError), pipeline.session.begin_nested():
        _run(pipeline, apply=True)

    assert calls["n"] == 5
    assert _statuses(pipeline, *reports) == before
    assert _count(pipeline.session, FinancialFact) == 0
    assert _count(pipeline.session, CandidateReviewEvent) == 0


def test_a_disagreeing_document_keeps_the_value_for_a_person(pipeline: Pipeline) -> None:
    pipeline.ingest(quarterly_report())
    rows = tuple(
        Row(r.label, ("150,001", r.values[1]), note=r.note)
        if r.label == "Property, plant and equipment"
        else r
        for r in FINANCIAL_POSITION.rows
    )
    pipeline.ingest(_balance_sheet_report(replace(FINANCIAL_POSITION, rows=rows)))

    result = _run(pipeline, apply=False)
    concepts = {(e.candidate.concept, e.candidate.period_end) for e in result.approvable}
    assert ("property_plant_and_equipment", date(2025, 9, 30)) not in concepts
    assert ("property_plant_and_equipment", date(2024, 12, 31)) in concepts
    assert len(result.approvable) == 2 * BALANCE_SHEET_ITEMS - 2


def test_a_disagreeing_vendor_keeps_the_value_for_a_person(
    pipeline: Pipeline, reports: tuple[IngestionJob, IngestionJob]
) -> None:
    source = pipeline.session.scalar(select(Source).where(Source.code == "test_fixture"))
    assert source is not None
    pipeline.session.add(
        ExternalObservation(
            company_id=synthetic_company(pipeline.session).id,
            source_id=source.id,
            source_field="balanceSheets.total_assets",
            source_label="Total Assets",
            concept="total_assets",
            statement_scope=StatementScope.UNCONSOLIDATED,
            period_type=PeriodType.INSTANT,
            period_end=date(2025, 9, 30),
            fiscal_label="FY2025 Q3",
            value=Decimal(260_000_000),  # ours: 250,000 thousand
            unit=FactUnit.MONETARY,
            currency="PKR",
            precision=Decimal(1_000_000),
            source_url="https://example.invalid/financials/SYNTH",
            retrieved_at=utc_now(),
            raw={},
        )
    )
    pipeline.session.flush()

    evaluations = _run(pipeline, apply=False).evaluations
    total_assets = [
        e
        for e in evaluations
        if e.candidate.concept == "total_assets" and e.candidate.period_end == date(2025, 9, 30)
    ]
    assert len(total_assets) == 2
    for evaluation in total_assets:
        assert evaluation.corroborations  # the other report agrees...
        assert [f.code for f in evaluation.reasons] == [FindingCode.VENDOR_DISAGREES]  # ...but


def test_cross_report_arithmetic_approves_flows(pipeline: Pipeline) -> None:
    nine_months = pipeline.ingest(quarterly_report())
    half_year = pipeline.ingest(Document(pages=(Page(statements=(HALF_YEAR,)),)))

    result = _run(pipeline, apply=True)
    flows = {
        (
            e.candidate.concept,
            e.candidate.period_type,
            e.candidate.period_start,
            e.candidate.period_end,
        )
        for e in result.approvable
        if e.candidate.statement_type is StatementType.PROFIT_OR_LOSS
    }
    expected = {
        (concept, period_type, date(year, start, 1), end)
        for concept in ("revenue", "cost_of_sales", "gross_profit")
        for year in (2024, 2025)
        for period_type, start, end in (
            (PeriodType.YEAR_TO_DATE, 1, date(year, 6, 30)),  # H1, from the half-year report
            (PeriodType.QUARTER, 7, date(year, 9, 30)),  # Q3, from the nine-month report
            (PeriodType.YEAR_TO_DATE, 1, date(year, 9, 30)),  # 9M, from the nine-month report
        )
    }
    assert flows == expected
    # The second quarter has no first quarter to add up with.
    q2 = pipeline.candidate(
        half_year, "revenue", PeriodType.QUARTER, statement_type=StatementType.PROFIT_OR_LOSS
    )
    assert q2.status is CandidateStatus.PENDING_REVIEW
    q3 = pipeline.candidate(
        nine_months, "revenue", PeriodType.QUARTER, statement_type=StatementType.PROFIT_OR_LOSS
    )
    assert q3.review_note is not None
    assert "2025-01-01 to 2025-06-30 80,000,000" in q3.review_note
    assert "= 2025-01-01 to 2025-09-30 120,000,000" in q3.review_note


# --- after ingestion ----------------------------------------------------------------


def test_ingestion_runs_the_policy_when_enabled(pipeline: Pipeline) -> None:
    pipeline.settings = pipeline.settings.model_copy(update={"auto_approval_enabled": True})
    quarterly = pipeline.ingest(quarterly_report())
    assert _count(pipeline.session, FinancialFact) == 0  # nothing corroborates it yet

    repeat = pipeline.ingest(_balance_sheet_report())
    assert repeat.status is JobStatus.SUCCEEDED
    # The new report corroborates its own values and the earlier report's.
    approved = [
        c
        for job in (quarterly, repeat)
        for c in pipeline.candidates(job)
        if c.status is CandidateStatus.APPROVED
    ]
    assert len(approved) == 2 * BALANCE_SHEET_ITEMS
    assert {c.reviewed_by for c in approved} == {POLICY_ACTOR}
    assert all("run by system:ingestion" in (c.review_note or "") for c in approved)


def test_a_failing_policy_does_not_fail_the_ingestion(
    pipeline: Pipeline, monkeypatch: pytest.MonkeyPatch
) -> None:
    pipeline.settings = pipeline.settings.model_copy(update={"auto_approval_enabled": True})

    def fail(*args: object, **kwargs: object) -> auto_approval.AutoApprovalRun:
        raise ConflictError("simulated policy failure")

    monkeypatch.setattr(auto_approval, "run", fail)
    pipeline.ingest(quarterly_report())
    job = pipeline.ingest(_balance_sheet_report())
    assert job.status is JobStatus.SUCCEEDED
    assert _count(pipeline.session, FinancialFact) == 0
    assert CandidateStatus.APPROVED not in _statuses(pipeline, job).values()


# --- API ------------------------------------------------------------------------------


def test_api_shows_the_assessment_and_the_policy_as_verifier(
    client: TestClient, pipeline: Pipeline, reports: tuple[IngestionJob, IngestionJob]
) -> None:
    quarterly, _ = reports
    pending = client.get(
        f"/api/v1/ingestion-jobs/{quarterly.id}/candidates",
        params={"status": "pending_review", "limit": 500},
    ).json()["items"]
    by_concept = {(c["concept"], c["period_type"], c["period_end"]): c for c in pending}
    assets = by_concept[("total_assets", "instant", "2025-09-30")]["auto_approval"]
    assert assets["policy"] == "corroboration-v5"
    assert assets["eligible"] is True
    assert [f["code"] for f in assets["corroborations"]] == ["same_value"]
    assert assets["reasons"] == []
    revenue = by_concept[("revenue", "quarter", "2025-09-30")]["auto_approval"]
    assert revenue["eligible"] is False
    assert [f["code"] for f in revenue["reasons"]] == ["no_corroboration"]

    _run(pipeline, apply=True)
    facts = client.get(
        "/api/v1/companies/SYNTH/facts", params={"concept": "total_assets", "limit": 10}
    ).json()["items"]
    assert facts
    history = facts[0]["verification_history"]
    assert [(e["to_status"], e["actor"]) for e in history] == [
        ("provisional", POLICY_ACTOR),
        ("verified", POLICY_ACTOR),
    ]
    assert "corroborated by the same value in" in history[-1]["reason"]
    assert _count(pipeline.session, FactVerificationEvent) == 2 * _count(
        pipeline.session, FinancialFact
    )


def _observe_total_assets(pipeline: Pipeline, source_code: str, precision: int) -> None:
    source = pipeline.session.scalar(select(Source).where(Source.code == source_code))
    assert source is not None
    pipeline.session.add(
        ExternalObservation(
            company_id=synthetic_company(pipeline.session).id,
            source_id=source.id,
            source_field="balance.total_assets",
            source_label="Total assets",
            concept="total_assets",
            statement_scope=StatementScope.UNCONSOLIDATED,
            period_type=PeriodType.INSTANT,
            period_end=date(2025, 9, 30),
            fiscal_label="FY2025 Q3",
            value=Decimal(250_000_000),  # ours: 250,000 thousand
            unit=FactUnit.MONETARY,
            currency="PKR",
            precision=Decimal(precision),
            source_url=f"https://example.invalid/{source_code}/SYNTH",
            retrieved_at=utc_now(),
            raw={},
        )
    )
    pipeline.session.flush()


def _total_assets_at_september(result: auto_approval.AutoApprovalRun) -> auto_approval.Evaluation:
    (found,) = [
        e
        for e in result.evaluations
        if e.candidate.concept == "total_assets" and e.candidate.period_end == date(2025, 9, 30)
    ]
    return found


def test_an_exact_full_precision_source_corroborates_a_value_one_report_states(
    pipeline: Pipeline,
) -> None:
    pipeline.ingest(quarterly_report())
    assert not _total_assets_at_september(_run(pipeline, apply=False)).eligible

    _observe_total_assets(pipeline, "scstrade", precision=1000)

    result = _run(pipeline, apply=True)
    evaluation = _total_assets_at_september(result)
    assert [f.code for f in evaluation.corroborations] == [FindingCode.FULL_PRECISION_SOURCE]
    assert evaluation.eligible
    assert evaluation.candidate.id in {e.candidate.id for e in result.approvable}
    # Nothing else in the report is corroborated.
    assert len(result.approvable) == 1


def test_the_same_figure_rounded_to_millions_does_not_corroborate(pipeline: Pipeline) -> None:
    pipeline.ingest(quarterly_report())
    _observe_total_assets(pipeline, "test_fixture", precision=1_000_000)

    evaluation = _total_assets_at_september(_run(pipeline, apply=False))
    assert [f.code for f in evaluation.reasons] == [FindingCode.NO_CORROBORATION]
