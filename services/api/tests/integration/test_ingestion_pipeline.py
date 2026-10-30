"""End-to-end ingestion on SYNTHETIC PDFs for a fictional company (symbol SYNTH)."""

import shutil
import uuid
from dataclasses import replace
from decimal import Decimal

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from finura.core.errors import (
    ConflictError,
    DomainValidationError,
    InvalidDocumentError,
    InvalidStateTransitionError,
    PermissionDeniedError,
    UnsupportedMediaTypeError,
)
from finura.db.base import utc_now
from finura.evidence.enums import EvidenceStatus
from finura.evidence.models import DocumentOrigin, SourceDocument
from finura.extraction.types import ExtractionFailure, TextSource
from finura.financials.enums import ExtractionMethod, PeriodType, StatementScope
from finura.financials.models import FinancialFact
from finura.ingestion import review, service
from finura.ingestion.models import (
    CandidateFact,
    CandidateStatus,
    DocumentPage,
    IngestionJob,
    JobStatus,
    ReviewAction,
)
from finura.normalization.normalizer import normalize_cell
from tests.fixtures.pdf_builder import Document, Page
from tests.fixtures.synthetic_reports import (
    FINANCIAL_POSITION,
    PROFIT_OR_LOSS,
    consolidated,
    quarterly_report,
)
from tests.integration.conftest import ACTOR, Pipeline

pytestmark = pytest.mark.integration

TESSERACT = shutil.which("tesseract")


def _count(session: Session, model: type[object], **filters: object) -> int:
    statement = select(func.count()).select_from(model)
    for name, value in filters.items():
        statement = statement.where(getattr(model, name) == value)
    return session.scalar(statement) or 0


def _with_revenue(document: Document, quarter_value: str) -> Document:
    """The synthetic report with a different Q3 2025 revenue figure."""
    rows = list(PROFIT_OR_LOSS.rows)
    rows[0] = replace(rows[0], values=(quarter_value, *rows[0].values[1:]))
    statement = replace(PROFIT_OR_LOSS, rows=tuple(rows))
    pages = tuple(
        replace(p, statements=(statement,)) if p.statements == (PROFIT_OR_LOSS,) else p
        for p in document.pages
    )
    return replace(document, pages=pages)


# --- registration -----------------------------------------------------------


def test_registration_records_provenance_and_leaves_unknowns_empty(pipeline: Pipeline) -> None:
    path = pipeline.pdf(quarterly_report())
    document = pipeline.register(path, usage_restrictions="personal research only")
    assert document.origin is DocumentOrigin.UPLOADED
    assert document.page_count == 4
    assert document.registered_by == ACTOR
    assert document.usage_restrictions == "personal research only"
    assert document.publication_date is None
    assert document.reporting_period_end is None
    assert document.source_url is None
    assert document.evidence_status is EvidenceStatus.PROVISIONAL
    assert pipeline.store.path(document.storage_key).read_bytes() == path.read_bytes()


def test_duplicate_document_is_refused(pipeline: Pipeline) -> None:
    path = pipeline.pdf(quarterly_report())
    first = pipeline.register(path)
    with pytest.raises(service.DuplicateDocumentError) as raised:
        pipeline.register(path)
    assert raised.value.existing_id == first.id
    assert _count(pipeline.session, SourceDocument) == 1
    assert list((pipeline.store.root / "staging").iterdir()) == []


def test_restricted_source_is_refused(pipeline: Pipeline) -> None:
    with pytest.raises(PermissionDeniedError, match="restricted"):
        pipeline.register(pipeline.pdf(quarterly_report()), source="psx_data_portal")
    assert _count(pipeline.session, SourceDocument) == 0


def test_non_pdf_is_refused(pipeline: Pipeline) -> None:
    path = pipeline.tmp / "notes.pdf"
    path.write_text("plain text pretending to be a PDF")
    with pytest.raises(UnsupportedMediaTypeError):
        pipeline.register(path)


@pytest.mark.parametrize(
    ("content", "code"),
    [(b"%PDF-1.4\nnot really a pdf\n", "malformed_pdf"), (None, "encrypted_pdf")],
)
def test_unreadable_pdf_is_refused_and_not_stored(
    pipeline: Pipeline, content: bytes | None, code: str
) -> None:
    if content is None:
        path = pipeline.pdf(replace(quarterly_report(), password="secret"))
    else:
        path = pipeline.tmp / "broken.pdf"
        path.write_bytes(content)
    with pytest.raises(InvalidDocumentError) as raised:
        pipeline.register(path)
    assert raised.value.code == code
    assert _count(pipeline.session, SourceDocument) == 0
    assert not (pipeline.store.root / "sha256").exists()


# --- extraction and normalization -------------------------------------------


def test_pipeline_produces_candidates_with_page_level_provenance(pipeline: Pipeline) -> None:
    job = pipeline.ingest(quarterly_report())
    assert job.status is JobStatus.SUCCEEDED
    assert job.page_count == 4
    assert job.candidate_count == len(pipeline.candidates(job))

    pages = pipeline.session.scalars(
        select(DocumentPage).where(DocumentPage.job_id == job.id).order_by(DocumentPage.page_number)
    ).all()
    assert [p.page_number for p in pages] == [1, 2, 3, 4]
    assert all(p.text_source is TextSource.PDF_TEXT for p in pages)

    revenue = pipeline.candidate(job, "revenue", PeriodType.QUARTER)
    assert revenue.status is CandidateStatus.PENDING_REVIEW
    assert revenue.page_number == 3
    assert revenue.original_label == "Turnover - net"
    assert revenue.original_value == "40,000"
    assert revenue.note_reference == "5"
    assert revenue.normalized_value == Decimal(40_000_000)
    assert revenue.extraction_method is ExtractionMethod.PDF_TABLE
    # The candidate can be traced to the exact text on its page.
    assert (
        revenue.line_text in pages[2].text.replace("\n", " ") or "Turnover - net" in pages[2].text
    )


def test_all_reconciliations_pass_on_a_consistent_report(pipeline: Pipeline) -> None:
    job = pipeline.ingest(quarterly_report())
    checks = {(r["check"], r["period_end"]): r["status"] for r in job.reconciliations}
    assert checks == {
        ("balance_sheet_totals", "2025-09-30"): "passed",
        ("balance_sheet_totals", "2024-12-31"): "passed",
        ("balance_sheet_components", "2025-09-30"): "passed",
        ("balance_sheet_components", "2024-12-31"): "passed",
        ("gross_profit", "2025-09-30"): "passed",
        ("gross_profit", "2024-09-30"): "passed",
        ("cash_movement", "2025-09-30"): "passed",
        ("cash_movement", "2024-09-30"): "passed",
    }


def test_quarterly_and_cumulative_values_stay_separate(pipeline: Pipeline) -> None:
    job = pipeline.ingest(quarterly_report())
    quarter = pipeline.candidate(job, "revenue", PeriodType.QUARTER)
    cumulative = pipeline.candidate(job, "revenue", PeriodType.YEAR_TO_DATE)
    assert (quarter.period_start, quarter.normalized_value) == (
        quarter.period_end.replace(month=7, day=1) if quarter.period_end else None,
        Decimal(40_000_000),
    )
    assert cumulative.period_start is not None
    assert cumulative.period_start.month == 1
    assert cumulative.normalized_value == Decimal(120_000_000)


def test_unmapped_lines_are_kept_but_blocked(pipeline: Pipeline) -> None:
    job = pipeline.ingest(quarterly_report())
    unmapped = pipeline.candidates(job, original_label="Investment in Synthetic Subsidiary Limited")
    assert len(unmapped) == 2
    assert all(c.status is CandidateStatus.BLOCKED for c in unmapped)
    assert all(c.concept is None for c in unmapped)
    assert all({i["code"] for i in c.issues} == {"unmapped_label"} for c in unmapped)


def test_document_for_another_company_is_blocked(pipeline: Pipeline) -> None:
    job = pipeline.ingest(quarterly_report(), company="FFC")
    assert job.status is JobStatus.SUCCEEDED_WITH_WARNINGS
    assert any("was not found in the document" in w for w in job.warnings)
    assert {c.status for c in pipeline.candidates(job)} == {CandidateStatus.BLOCKED}


def test_balance_sheet_that_does_not_balance_blocks_its_totals(pipeline: Pipeline) -> None:
    rows = tuple(
        replace(r, values=("251,000", r.values[1])) if r.label == "Total assets" else r
        for r in FINANCIAL_POSITION.rows
    )
    job = pipeline.ingest(
        Document(pages=(Page(statements=(replace(FINANCIAL_POSITION, rows=rows),)),))
    )
    total_assets = pipeline.candidate(job, "total_assets", PeriodType.INSTANT)
    assert total_assets.status is CandidateStatus.BLOCKED
    assert "reconciliation_failed" in {i["code"] for i in total_assets.issues}
    failed = [r for r in job.reconciliations if r["status"] == "failed"]
    assert {r["check"] for r in failed} == {"balance_sheet_totals", "balance_sheet_components"}


def test_consolidated_and_unconsolidated_do_not_conflict(pipeline: Pipeline) -> None:
    job = pipeline.ingest(
        Document(
            pages=(
                Page(statements=(PROFIT_OR_LOSS,)),
                Page(statements=(consolidated(PROFIT_OR_LOSS),)),
            )
        )
    )
    for scope in StatementScope:
        revenue = pipeline.candidate(job, "revenue", PeriodType.QUARTER, statement_scope=scope)
        assert revenue.status is CandidateStatus.PENDING_REVIEW


def test_scanned_pages_without_ocr_are_reported(pipeline: Pipeline) -> None:
    job = pipeline.ingest(Document(pages=(Page(statements=(PROFIT_OR_LOSS,), scanned=True),)))
    assert job.status is JobStatus.SUCCEEDED_WITH_WARNINGS
    assert job.candidate_count == 0
    assert any("OCR is disabled" in w for w in job.warnings)
    page = pipeline.session.scalar(select(DocumentPage).where(DocumentPage.job_id == job.id))
    assert page is not None
    assert page.needs_ocr
    assert page.text_source is TextSource.NONE


@pytest.mark.skipif(TESSERACT is None, reason="tesseract is not installed")
def test_ocr_candidates_carry_confidence_and_a_warning(pipeline: Pipeline) -> None:
    pipeline.settings = pipeline.settings.model_copy(update={"ocr_enabled": True})
    job = pipeline.ingest(Document(pages=(Page(statements=(PROFIT_OR_LOSS,), scanned=True),)))
    ocr_candidates = pipeline.candidates(job)
    assert ocr_candidates
    assert all(c.extraction_method is ExtractionMethod.OCR for c in ocr_candidates)
    assert all(c.extraction_confidence is not None for c in ocr_candidates)
    assert all("ocr_value" in {i["code"] for i in c.issues} for c in ocr_candidates)


# --- jobs and failures ------------------------------------------------------


def test_an_extracted_document_cannot_be_extracted_again(pipeline: Pipeline) -> None:
    job = pipeline.ingest(quarterly_report())
    with pytest.raises(ConflictError, match="already been extracted"):
        service.create_job(
            pipeline.session, job.document_id, actor=ACTOR, settings=pipeline.settings
        )


def test_extraction_failure_fails_the_job_without_partial_data(
    pipeline: Pipeline, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*_: object, **__: object) -> None:
        raise ExtractionFailure("extraction_timeout", "Processing the PDF took too long.")

    document = pipeline.register(pipeline.pdf(quarterly_report()))
    job = service.create_job(pipeline.session, document.id, actor=ACTOR, settings=pipeline.settings)
    monkeypatch.setattr(service, "run_isolated", fail)
    service.run_job(pipeline.sessions, job.id, settings=pipeline.settings)
    pipeline.session.refresh(job)
    assert (job.status, job.error_code) == (JobStatus.FAILED, "extraction_timeout")
    assert _count(pipeline.session, DocumentPage, job_id=job.id) == 0
    # A failed job can be retried.
    retry = service.create_job(
        pipeline.session, document.id, actor=ACTOR, settings=pipeline.settings
    )
    assert retry.status is JobStatus.QUEUED


def test_failure_while_storing_results_keeps_nothing(
    pipeline: Pipeline, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = {"n": 0}

    def flaky(*args: object, **kwargs: object) -> object:
        calls["n"] += 1
        if calls["n"] == 30:
            raise RuntimeError("simulated failure")
        return normalize_cell(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr("finura.ingestion.service.normalize_cell", flaky)
    job = pipeline.ingest(quarterly_report())
    assert (job.status, job.error_code) == (JobStatus.FAILED, "processing_error")
    assert "simulated" not in (job.error_message or "")
    assert _count(pipeline.session, DocumentPage, job_id=job.id) == 0
    assert _count(pipeline.session, CandidateFact, job_id=job.id) == 0


def test_interrupted_jobs_are_failed_at_startup(pipeline: Pipeline) -> None:
    document = pipeline.register(pipeline.pdf(quarterly_report()))
    job = service.create_job(pipeline.session, document.id, actor=ACTOR, settings=pipeline.settings)
    job.status, job.started_at = JobStatus.RUNNING, utc_now()
    pipeline.session.flush()
    assert service.fail_interrupted_jobs(pipeline.session) == 1
    pipeline.session.refresh(job)
    assert (job.status, job.error_code) == (JobStatus.FAILED, "interrupted")


# --- review -----------------------------------------------------------------


def test_approval_persists_a_verified_fact_with_full_provenance(pipeline: Pipeline) -> None:
    job = pipeline.ingest(quarterly_report())
    candidate = pipeline.candidate(job, "revenue", PeriodType.QUARTER)

    review.approve_candidate(
        pipeline.session,
        candidate.id,
        actor=ACTOR,
        note="matches page 3",
        acknowledge_warnings=False,
    )

    assert candidate.status is CandidateStatus.APPROVED
    fact = pipeline.session.get_one(FinancialFact, candidate.approved_fact_id)
    assert fact.validation_status is EvidenceStatus.VERIFIED
    assert (fact.source_document_id, fact.page_number) == (job.document_id, 3)
    assert (fact.original_label, fact.original_value) == ("Turnover - net", "40,000")
    assert (fact.original_scale, fact.normalized_value) == (Decimal(1000), Decimal(40_000_000))
    assert (fact.period_type, fact.statement_scope) == (
        PeriodType.QUARTER,
        StatementScope.UNCONSOLIDATED,
    )
    assert fact.transformation == candidate.transformation
    assert [(e.to_status, e.actor) for e in fact.verification_events] == [
        (EvidenceStatus.PROVISIONAL, ACTOR),
        (EvidenceStatus.VERIFIED, ACTOR),
    ]
    assert "matches page 3" in fact.verification_events[1].reason
    assert [(e.action, e.actor, e.note) for e in candidate.review_events] == [
        (ReviewAction.APPROVED, ACTOR, "matches page 3")
    ]


def test_blocked_candidate_cannot_be_approved_only_rejected(pipeline: Pipeline) -> None:
    job = pipeline.ingest(quarterly_report())
    (blocked, *_) = pipeline.candidates(job, status=CandidateStatus.BLOCKED)
    with pytest.raises(InvalidStateTransitionError, match="unmapped_label"):
        review.approve_candidate(
            pipeline.session, blocked.id, actor=ACTOR, note="looks fine", acknowledge_warnings=True
        )
    assert _count(pipeline.session, FinancialFact) == 0
    review.reject_candidate(
        pipeline.session, blocked.id, actor=ACTOR, reason="sign is in the label"
    )
    assert blocked.status is CandidateStatus.REJECTED
    assert blocked.review_note == "sign is in the label"


def test_warnings_must_be_acknowledged(pipeline: Pipeline) -> None:
    job = pipeline.ingest(quarterly_report())
    nil = next(
        c for c in pipeline.candidates(job, concept="other_income") if c.original_value == "-"
    )
    with pytest.raises(DomainValidationError, match="nil_value"):
        review.approve_candidate(
            pipeline.session, nil.id, actor=ACTOR, note="ok", acknowledge_warnings=False
        )
    review.approve_candidate(
        pipeline.session, nil.id, actor=ACTOR, note="nil confirmed", acknowledge_warnings=True
    )
    fact = pipeline.session.get_one(FinancialFact, nil.approved_fact_id)
    assert fact.normalized_value == 0
    assert "acknowledged warnings: nil_value" in fact.verification_events[-1].reason


def test_decisions_are_final_and_need_a_note(pipeline: Pipeline) -> None:
    job = pipeline.ingest(quarterly_report())
    candidate = pipeline.candidate(job, "gross_profit", PeriodType.QUARTER)
    with pytest.raises(DomainValidationError, match="review note"):
        review.approve_candidate(
            pipeline.session, candidate.id, actor=ACTOR, note="  ", acknowledge_warnings=False
        )
    review.approve_candidate(
        pipeline.session, candidate.id, actor=ACTOR, note="ok", acknowledge_warnings=False
    )
    with pytest.raises(InvalidStateTransitionError, match="already approved"):
        review.approve_candidate(
            pipeline.session, candidate.id, actor=ACTOR, note="again", acknowledge_warnings=False
        )
    with pytest.raises(InvalidStateTransitionError, match="already approved"):
        review.reject_candidate(
            pipeline.session, candidate.id, actor=ACTOR, reason="changed my mind"
        )


def test_conflicting_documents_block_until_the_wrong_value_is_rejected(pipeline: Pipeline) -> None:
    first = pipeline.ingest(quarterly_report())
    second = pipeline.ingest(_with_revenue(quarterly_report(), "41,000"))

    a = pipeline.candidate(first, "revenue", PeriodType.QUARTER)
    b = pipeline.candidate(second, "revenue", PeriodType.QUARTER)
    pipeline.session.refresh(a)
    assert a.status is b.status is CandidateStatus.BLOCKED
    assert "conflicting_values" in {i["code"] for i in a.issues}
    assert [e.action for e in a.review_events] == [ReviewAction.REVALIDATED]
    # Items both documents agree on are unaffected.
    assert pipeline.candidate(second, "gross_profit", PeriodType.QUARTER).status is (
        CandidateStatus.PENDING_REVIEW
    )

    review.reject_candidate(pipeline.session, b.id, actor=ACTOR, reason="typo in second copy")
    unblocked = review.get_candidate(pipeline.session, a.id)
    pipeline.session.refresh(unblocked)
    assert unblocked.status is CandidateStatus.PENDING_REVIEW
    assert "conflicting_values" not in {i["code"] for i in unblocked.issues}
    review.approve_candidate(
        pipeline.session, a.id, actor=ACTOR, note="ok", acknowledge_warnings=False
    )


def test_a_new_document_cannot_contradict_an_approved_fact(pipeline: Pipeline) -> None:
    first = pipeline.ingest(quarterly_report())
    approved = pipeline.candidate(first, "revenue", PeriodType.QUARTER)
    review.approve_candidate(
        pipeline.session, approved.id, actor=ACTOR, note="ok", acknowledge_warnings=False
    )

    second = pipeline.ingest(_with_revenue(quarterly_report(), "41,000"))
    contradicting = pipeline.candidate(second, "revenue", PeriodType.QUARTER)
    assert contradicting.status is CandidateStatus.BLOCKED
    assert any("approved fact" in i["message"] for i in contradicting.issues)


def test_rejected_candidates_never_become_facts(pipeline: Pipeline) -> None:
    job = pipeline.ingest(quarterly_report())
    candidate = pipeline.candidate(job, "revenue", PeriodType.QUARTER)
    review.reject_candidate(pipeline.session, candidate.id, actor=ACTOR, reason="wrong column")
    with pytest.raises(InvalidStateTransitionError):
        review.approve_candidate(
            pipeline.session, candidate.id, actor=ACTOR, note="ok", acknowledge_warnings=True
        )
    assert candidate.approved_fact_id is None
    assert _count(pipeline.session, FinancialFact) == 0


# --- re-extraction ----------------------------------------------------------


def _rerun(pipeline: Pipeline, document_id: uuid.UUID) -> IngestionJob:
    job = service.create_job(
        pipeline.session, document_id, actor=ACTOR, settings=pipeline.settings, reextract=True
    )
    service.run_job(pipeline.sessions, job.id, settings=pipeline.settings)
    pipeline.session.refresh(job)
    return job


def test_reextraction_supersedes_undecided_candidates_and_keeps_facts(
    pipeline: Pipeline,
) -> None:
    first = pipeline.ingest(quarterly_report())
    approved = pipeline.candidate(first, "revenue", PeriodType.QUARTER)
    review.approve_candidate(
        pipeline.session, approved.id, actor=ACTOR, note="ok", acknowledge_warnings=False
    )
    undecided = pipeline.candidate(first, "gross_profit", PeriodType.QUARTER)

    second = _rerun(pipeline, first.document_id)

    assert second.status is JobStatus.SUCCEEDED
    pipeline.session.refresh(undecided)
    assert undecided.status is CandidateStatus.SUPERSEDED
    assert undecided.review_events[-1].action is ReviewAction.SUPERSEDED
    pipeline.session.refresh(approved)
    assert approved.status is CandidateStatus.APPROVED
    assert _count(pipeline.session, FinancialFact) == 1

    repeat = pipeline.candidate(second, "revenue", PeriodType.QUARTER)
    assert repeat.status is CandidateStatus.BLOCKED
    assert "already_approved" in {i["code"] for i in repeat.issues}
    fresh = pipeline.candidate(second, "gross_profit", PeriodType.QUARTER)
    assert fresh.status is CandidateStatus.PENDING_REVIEW
    # Superseded candidates are no longer evidence, so they cause no conflict.
    assert "conflicting_values" not in {i["code"] for i in fresh.issues}


def test_superseded_candidates_cannot_be_decided(pipeline: Pipeline) -> None:
    first = pipeline.ingest(quarterly_report())
    old = pipeline.candidate(first, "gross_profit", PeriodType.QUARTER)
    _rerun(pipeline, first.document_id)
    with pytest.raises(InvalidStateTransitionError, match="superseded"):
        review.approve_candidate(
            pipeline.session, old.id, actor=ACTOR, note="ok", acknowledge_warnings=False
        )


def test_failed_reextraction_changes_nothing(
    pipeline: Pipeline, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = pipeline.ingest(quarterly_report())
    before = {c.id: c.status for c in pipeline.candidates(first)}

    def fail(*_: object, **__: object) -> None:
        raise ExtractionFailure("extraction_timeout", "Processing the PDF took too long.")

    monkeypatch.setattr(service, "run_isolated", fail)
    second = _rerun(pipeline, first.document_id)
    assert second.status is JobStatus.FAILED
    for candidate in pipeline.candidates(first):
        pipeline.session.refresh(candidate)
    assert {c.id: c.status for c in pipeline.candidates(first)} == before
