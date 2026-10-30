"""Batch review on SYNTHETIC documents: preview, explicit confirmation, all-or-nothing apply."""

from datetime import date, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from finura.core.errors import (
    ConflictError,
    DomainValidationError,
    NotFoundError,
    PermissionDeniedError,
)
from finura.db.base import utc_now
from finura.evidence.enums import EvidenceStatus
from finura.financials.enums import PeriodType, StatementType
from finura.financials.models import FinancialFact
from finura.ingestion import batch_review, review, service
from finura.ingestion.batch_review import BatchClosedError, EmptyBatchError, StaleBatchError
from finura.ingestion.models import (
    BatchDecision,
    BatchStatus,
    CandidateFact,
    CandidateReviewEvent,
    CandidateStatus,
    IngestionJob,
    ReviewAction,
    ReviewBatch,
)
from finura.ingestion.schemas import BatchFilters
from tests.fixtures.pdf_builder import Document, Page
from tests.fixtures.synthetic_reports import FINANCIAL_POSITION, quarterly_report
from tests.integration.conftest import ACTOR, Pipeline

pytestmark = pytest.mark.integration

OTHER_REVIEWER = "test:another-reviewer"
BALANCE_SHEET = BatchFilters(statement_type=StatementType.FINANCIAL_POSITION)
BALANCE_SHEET_ITEMS = 18  # 9 mapped rows x 2 dates in the synthetic statement


def _count(session: Session, model: type[object], **filters: object) -> int:
    statement = select(func.count()).select_from(model)
    for name, value in filters.items():
        statement = statement.where(getattr(model, name) == value)
    return session.scalar(statement) or 0


def _preview(
    pipeline: Pipeline,
    filters: BatchFilters = BALANCE_SHEET,
    *,
    decision: BatchDecision = BatchDecision.APPROVE,
    acknowledge: frozenset[str] = frozenset(),
    actor: str = ACTOR,
) -> ReviewBatch:
    return batch_review.create_batch(
        pipeline.session,
        company_symbol="SYNTH",
        decision=decision,
        filters=filters,
        acknowledge_warnings=acknowledge,
        actor=actor,
        settings=pipeline.settings,
    )


def _apply(pipeline: Pipeline, batch: ReviewBatch, *, actor: str = ACTOR) -> ReviewBatch:
    return batch_review.apply_batch(
        pipeline.session,
        batch.id,
        actor=actor,
        note="checked against page 2 of the synthetic report",
        confirm_item_count=batch.item_count,
    )


def _statuses(pipeline: Pipeline, job: IngestionJob) -> dict[object, CandidateStatus]:
    pipeline.session.expire_all()
    return {c.id: c.status for c in pipeline.candidates(job)}


@pytest.fixture
def report(pipeline: Pipeline) -> IngestionJob:
    return pipeline.ingest(quarterly_report())


# --- preview ----------------------------------------------------------------


def test_preview_decides_nothing(pipeline: Pipeline, report: IngestionJob) -> None:
    before = _statuses(pipeline, report)
    batch = _preview(pipeline)
    assert batch.status is BatchStatus.PREVIEWED
    assert batch.item_count == BALANCE_SHEET_ITEMS == len(batch.items)
    assert _statuses(pipeline, report) == before
    assert _count(pipeline.session, FinancialFact) == 0
    assert _count(pipeline.session, CandidateReviewEvent) == 0


def test_default_approval_batch_holds_only_clean_pending_candidates(
    pipeline: Pipeline, report: IngestionJob
) -> None:
    batch = _preview(pipeline, BatchFilters())
    candidates = batch_review.batch_candidates(pipeline.session, batch)
    assert {c.status for c in candidates} == {CandidateStatus.PENDING_REVIEW}
    assert all(c.issues == [] for c in candidates)
    excluded = {c.id for c in pipeline.candidates(report)} - {c.id for c in candidates}
    excluded_codes = {
        i["code"] for c in pipeline.candidates(report) if c.id in excluded for i in c.issues
    }
    assert excluded_codes == {"unmapped_label", "nil_value"}  # blocked + warning-bearing


def test_warnings_are_included_only_when_acknowledged_by_code(
    pipeline: Pipeline, report: IngestionJob
) -> None:
    other_income = BatchFilters(concept="other_income")
    without = _preview(pipeline, other_income)
    with_ack = _preview(pipeline, other_income, acknowledge=frozenset({"nil_value"}))
    assert with_ack.item_count == without.item_count + 1
    assert with_ack.acknowledged_warnings == ["nil_value"]
    with pytest.raises(EmptyBatchError):
        _preview(
            pipeline,
            BatchFilters(
                concept="other_income", period_end=date(2024, 9, 30), period_type=PeriodType.QUARTER
            ),
            acknowledge=frozenset({"some_other_warning"}),
        )


def test_warnings_cannot_be_acknowledged_for_rejection(
    pipeline: Pipeline, report: IngestionJob
) -> None:
    with pytest.raises(DomainValidationError, match="approval batch"):
        _preview(pipeline, decision=BatchDecision.REJECT, acknowledge=frozenset({"nil_value"}))


def test_filters_narrow_the_batch(pipeline: Pipeline, report: IngestionJob) -> None:
    current = _preview(
        pipeline,
        BatchFilters(statement_type=StatementType.FINANCIAL_POSITION, period_end=date(2025, 9, 30)),
    )
    assert current.item_count == BALANCE_SHEET_ITEMS // 2
    one = _preview(pipeline, BatchFilters(concept="total_assets", document_id=report.document_id))
    assert one.item_count == 2


def test_empty_batch_is_refused(pipeline: Pipeline, report: IngestionJob) -> None:
    with pytest.raises(EmptyBatchError):
        _preview(pipeline, BatchFilters(period_end=date(2001, 1, 1)))
    assert _count(pipeline.session, ReviewBatch) == 0


def test_oversized_batch_is_refused(pipeline: Pipeline, report: IngestionJob) -> None:
    pipeline.settings = pipeline.settings.model_copy(update={"review_batch_max_items": 5})
    with pytest.raises(DomainValidationError, match="Narrow the filters"):
        _preview(pipeline)


def test_unknown_company_is_not_found(pipeline: Pipeline, report: IngestionJob) -> None:
    with pytest.raises(NotFoundError):
        batch_review.create_batch(
            pipeline.session,
            company_symbol="NOPE",
            decision=BatchDecision.APPROVE,
            filters=BatchFilters(),
            acknowledge_warnings=frozenset(),
            actor=ACTOR,
            settings=pipeline.settings,
        )


# --- apply ------------------------------------------------------------------


def test_apply_approves_every_item_with_an_individual_audit_event(
    pipeline: Pipeline, report: IngestionJob
) -> None:
    batch = _apply(pipeline, _preview(pipeline))

    assert batch.status is BatchStatus.APPLIED
    assert (batch.applied_by, batch.note) == (
        ACTOR,
        "checked against page 2 of the synthetic report",
    )
    candidates = batch_review.batch_candidates(pipeline.session, batch)
    assert {c.status for c in candidates} == {CandidateStatus.APPROVED}
    assert _count(pipeline.session, FinancialFact) == BALANCE_SHEET_ITEMS

    events = batch_review.batch_audit(pipeline.session, batch.id)
    assert len(events) == BALANCE_SHEET_ITEMS
    assert {e.candidate_id for e in events} == {c.id for c in candidates}
    for event, candidate in zip(events, candidates, strict=True):
        assert (event.action, event.actor, event.batch_id) == (
            ReviewAction.APPROVED,
            ACTOR,
            batch.id,
        )
        assert event.note == batch.note
        assert event.evidence is not None
        evidence = event.evidence
        assert evidence["document_id"] == str(report.document_id)
        assert len(evidence["document_sha256"]) == 64
        assert evidence["page_number"] == 2
        assert evidence["original_value"] == candidate.original_value
        assert evidence["normalized_value"] == str(candidate.normalized_value)
        assert evidence["approved_fact_id"] == str(candidate.approved_fact_id)
        fact = pipeline.session.get_one(FinancialFact, candidate.approved_fact_id)
        assert fact.validation_status is EvidenceStatus.VERIFIED
        assert str(batch.id) in fact.verification_events[-1].reason


def test_reject_batch_records_every_rejection(pipeline: Pipeline, report: IngestionJob) -> None:
    blocked = BatchFilters(statement_type=StatementType.CASH_FLOWS)
    batch = _preview(pipeline, blocked, decision=BatchDecision.REJECT)
    candidates = batch_review.batch_candidates(pipeline.session, batch)
    assert CandidateStatus.BLOCKED in {c.status for c in candidates}  # rejecting blocked is allowed
    _apply(pipeline, batch)
    assert {c.status for c in batch_review.batch_candidates(pipeline.session, batch)} == {
        CandidateStatus.REJECTED
    }
    assert _count(pipeline.session, FinancialFact) == 0
    events = batch_review.batch_audit(pipeline.session, batch.id)
    assert {e.action for e in events} == {ReviewAction.REJECTED}
    assert len(events) == batch.item_count


def test_duplicate_submission_is_refused(pipeline: Pipeline, report: IngestionJob) -> None:
    batch = _apply(pipeline, _preview(pipeline))
    with pytest.raises(BatchClosedError, match="already applied"):
        _apply(pipeline, batch)
    assert _count(pipeline.session, FinancialFact) == BALANCE_SHEET_ITEMS
    assert len(batch_review.batch_audit(pipeline.session, batch.id)) == BALANCE_SHEET_ITEMS


def test_confirmation_must_repeat_the_previewed_count(
    pipeline: Pipeline, report: IngestionJob
) -> None:
    batch = _preview(pipeline)
    with pytest.raises(DomainValidationError, match="confirmation does not match"):
        batch_review.apply_batch(
            pipeline.session, batch.id, actor=ACTOR, note="ok", confirm_item_count=1
        )
    with pytest.raises(DomainValidationError, match="note"):
        batch_review.apply_batch(
            pipeline.session, batch.id, actor=ACTOR, note="  ", confirm_item_count=batch.item_count
        )
    assert _count(pipeline.session, FinancialFact) == 0


def test_only_the_previewing_reviewer_can_apply_or_cancel(
    pipeline: Pipeline, report: IngestionJob
) -> None:
    batch = _preview(pipeline)
    with pytest.raises(PermissionDeniedError):
        _apply(pipeline, batch, actor=OTHER_REVIEWER)
    with pytest.raises(PermissionDeniedError):
        batch_review.cancel_batch(pipeline.session, batch.id, actor=OTHER_REVIEWER)
    assert _count(pipeline.session, FinancialFact) == 0


def test_cancelled_batch_cannot_be_applied(pipeline: Pipeline, report: IngestionJob) -> None:
    batch = _preview(pipeline)
    batch_review.cancel_batch(pipeline.session, batch.id, actor=ACTOR)
    with pytest.raises(BatchClosedError, match="cancelled"):
        _apply(pipeline, batch)


def test_expired_preview_is_stale(pipeline: Pipeline, report: IngestionJob) -> None:
    batch = _preview(pipeline)
    batch.expires_at = utc_now() - timedelta(seconds=1)
    pipeline.session.flush()
    with pytest.raises(StaleBatchError, match="expired"):
        _apply(pipeline, batch)
    assert _count(pipeline.session, FinancialFact) == 0


# --- stale previews -----------------------------------------------------------


def test_preview_is_stale_after_an_item_was_decided_individually(
    pipeline: Pipeline, report: IngestionJob
) -> None:
    batch = _preview(pipeline)
    first = batch.items[0].candidate_id
    review.reject_candidate(pipeline.session, first, actor=ACTOR, reason="wrong column")
    before = _statuses(pipeline, report)

    with pytest.raises(StaleBatchError, match="1 of 18 candidates changed"):
        _apply(pipeline, batch)

    assert _statuses(pipeline, report) == before
    assert _count(pipeline.session, FinancialFact) == 0
    assert pipeline.session.get_one(ReviewBatch, batch.id).status is BatchStatus.PREVIEWED


def test_preview_is_stale_after_a_new_conflict(pipeline: Pipeline, report: IngestionJob) -> None:
    batch = _preview(pipeline)
    rows = tuple(
        r.__class__(r.label, ("150,001", r.values[1]), r.note)
        if r.label == "Property, plant and equipment"
        else r
        for r in FINANCIAL_POSITION.rows
    )
    contradicting = FINANCIAL_POSITION.__class__(**{**FINANCIAL_POSITION.__dict__, "rows": rows})
    pipeline.ingest(Document(pages=(Page(statements=(contradicting,)),)))

    with pytest.raises(StaleBatchError, match="changed since the preview"):
        _apply(pipeline, batch)
    assert _count(pipeline.session, FinancialFact) == 0


def test_preview_is_stale_after_reextraction(pipeline: Pipeline, report: IngestionJob) -> None:
    batch = _preview(pipeline)
    job = service.create_job(
        pipeline.session,
        report.document_id,
        actor=ACTOR,
        settings=pipeline.settings,
        reextract=True,
    )
    service.run_job(pipeline.sessions, job.id, settings=pipeline.settings)

    with pytest.raises(StaleBatchError):
        _apply(pipeline, batch)
    assert _count(pipeline.session, FinancialFact) == 0


# --- integrity ----------------------------------------------------------------


def test_failure_midway_rolls_back_the_whole_batch(
    pipeline: Pipeline, report: IngestionJob, monkeypatch: pytest.MonkeyPatch
) -> None:
    batch = _preview(pipeline)
    real = review.approve_candidate
    calls = {"n": 0}

    def flaky(*args: object, **kwargs: object) -> CandidateFact:
        calls["n"] += 1
        if calls["n"] == 5:
            raise ConflictError("simulated failure while recording a fact")
        return real(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(review, "approve_candidate", flaky)
    before = _statuses(pipeline, report)

    with pytest.raises(StaleBatchError), pipeline.session.begin_nested():
        _apply(pipeline, batch)  # the request/CLI transaction is emulated by the savepoint

    assert calls["n"] == 5
    assert _statuses(pipeline, report) == before
    assert _count(pipeline.session, FinancialFact) == 0
    assert _count(pipeline.session, CandidateReviewEvent) == 0
    assert pipeline.session.get_one(ReviewBatch, batch.id).status is BatchStatus.PREVIEWED


def test_approved_decisions_are_never_reversed(pipeline: Pipeline, report: IngestionJob) -> None:
    approved = _apply(pipeline, _preview(pipeline))
    approved_ids = {item.candidate_id for item in approved.items}
    # A later reject batch over the same statement cannot include them.
    with pytest.raises(EmptyBatchError):
        _preview(pipeline, decision=BatchDecision.REJECT)
    for candidate_id in approved_ids:
        assert pipeline.session.get_one(CandidateFact, candidate_id).status is (
            CandidateStatus.APPROVED
        )
    assert _count(pipeline.session, FinancialFact) == BALANCE_SHEET_ITEMS


def test_single_approvals_also_record_evidence(pipeline: Pipeline, report: IngestionJob) -> None:
    candidate = pipeline.candidate(report, "total_assets", PeriodType.INSTANT)
    review.approve_candidate(
        pipeline.session, candidate.id, actor=ACTOR, note="ok", acknowledge_warnings=False
    )
    (event,) = candidate.review_events
    assert event.batch_id is None
    assert event.evidence is not None
    assert event.evidence["concept"] == "total_assets"
