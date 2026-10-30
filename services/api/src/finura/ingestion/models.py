"""Ingestion jobs, extracted pages and candidate facts.

Candidate facts are kept apart from ``financial_facts``: a candidate is what the
extractor *read*, and becomes a financial fact only through an explicit,
audited reviewer approval.
"""

import uuid
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import CheckConstraint, ForeignKey, Numeric, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from finura.db.base import (
    Base,
    CreatedAtMixin,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
    enum_column_type,
)
from finura.extraction.types import TextSource
from finura.financials.enums import (
    ExtractionMethod,
    FactUnit,
    PeriodType,
    StatementScope,
    StatementType,
)


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    SUCCEEDED_WITH_WARNINGS = "succeeded_with_warnings"
    FAILED = "failed"


ACTIVE_JOB_STATUSES = frozenset({JobStatus.QUEUED, JobStatus.RUNNING})
SUCCESSFUL_JOB_STATUSES = frozenset({JobStatus.SUCCEEDED, JobStatus.SUCCEEDED_WITH_WARNINGS})


class CandidateStatus(StrEnum):
    PENDING_REVIEW = "pending_review"
    """No blocking issues; awaiting an explicit reviewer decision."""
    BLOCKED = "blocked"
    """Has at least one error-severity issue; can only be rejected."""
    APPROVED = "approved"
    REJECTED = "rejected"
    SUPERSEDED = "superseded"
    """Left undecided when the document was re-extracted; no longer evidence."""


REVIEWED_STATUSES = frozenset({CandidateStatus.APPROVED, CandidateStatus.REJECTED})
FINAL_STATUSES = REVIEWED_STATUSES | {CandidateStatus.SUPERSEDED}


class ReviewAction(StrEnum):
    APPROVED = "approved"
    REJECTED = "rejected"
    REVALIDATED = "revalidated"
    SUPERSEDED = "superseded"


class IngestionJob(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "ingestion_jobs"

    document_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("source_documents.id"), index=True)
    status: Mapped[JobStatus] = mapped_column(enum_column_type(JobStatus, "job_status"))
    requested_by: Mapped[str] = mapped_column(String(128))
    extractor_version: Mapped[str] = mapped_column(String(32))
    ocr_enabled: Mapped[bool]
    page_count: Mapped[int | None]
    candidate_count: Mapped[int] = mapped_column(default=0)
    warnings: Mapped[list[str]] = mapped_column(JSONB, default=list)
    reconciliations: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_message: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]

    __table_args__ = (
        CheckConstraint(
            "status <> 'failed' OR error_code IS NOT NULL", name="failed_has_error_code"
        ),
        CheckConstraint(
            "(status IN ('succeeded', 'succeeded_with_warnings', 'failed')) "
            "= (finished_at IS NOT NULL)",
            name="finished_at_iff_terminal",
        ),
        CheckConstraint("candidate_count >= 0", name="candidate_count_non_negative"),
    )


class DocumentPage(Base, UUIDPrimaryKeyMixin, CreatedAtMixin):
    """The original text of one page as read by one ingestion job."""

    __tablename__ = "document_pages"

    job_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("ingestion_jobs.id", ondelete="CASCADE"), index=True
    )
    document_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("source_documents.id"), index=True)
    page_number: Mapped[int]
    text: Mapped[str] = mapped_column(Text)
    text_source: Mapped[TextSource] = mapped_column(enum_column_type(TextSource, "text_source"))
    needs_ocr: Mapped[bool]
    ocr_confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    statement_type: Mapped[StatementType | None] = mapped_column(
        enum_column_type(StatementType, "page_statement_type")
    )
    statement_scope: Mapped[StatementScope | None] = mapped_column(
        enum_column_type(StatementScope, "page_statement_scope")
    )
    warnings: Mapped[list[str]] = mapped_column(JSONB, default=list)

    __table_args__ = (
        UniqueConstraint("job_id", "page_number", name="uq_document_pages_job_page"),
        CheckConstraint("page_number >= 1", name="page_number_positive"),
        CheckConstraint(
            "(text_source = 'ocr') = (ocr_confidence IS NOT NULL)", name="ocr_has_confidence"
        ),
    )


class CandidateFact(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A value read from a document, with whatever normalization succeeded.

    Normalized fields stay NULL when they could not be determined from the
    document; the reasons are recorded in ``issues``.
    """

    __tablename__ = "candidate_facts"

    job_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("ingestion_jobs.id", ondelete="CASCADE"), index=True
    )
    document_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("source_documents.id"), index=True)
    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id"), index=True)

    # Evidence: exactly what was read and where.
    page_number: Mapped[int | None]
    table_reference: Mapped[str | None] = mapped_column(String(256))
    line_text: Mapped[str] = mapped_column(Text)
    column_header: Mapped[str] = mapped_column(Text)
    note_reference: Mapped[str | None] = mapped_column(String(32))
    original_label: Mapped[str] = mapped_column(Text)
    original_value: Mapped[str] = mapped_column(String(64))
    extraction_method: Mapped[ExtractionMethod] = mapped_column(
        enum_column_type(ExtractionMethod, "candidate_extraction_method")
    )
    extraction_confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))

    # Normalization (NULL = could not be determined).
    concept: Mapped[str | None] = mapped_column(String(128), index=True)
    mapping_method: Mapped[str | None] = mapped_column(String(32))
    original_scale: Mapped[Decimal | None] = mapped_column(Numeric)
    normalized_value: Mapped[Decimal | None] = mapped_column(Numeric)
    currency: Mapped[str | None] = mapped_column(String(3))
    unit: Mapped[FactUnit | None] = mapped_column(enum_column_type(FactUnit, "candidate_unit"))
    period_start: Mapped[date | None]
    period_end: Mapped[date | None]
    period_type: Mapped[PeriodType | None] = mapped_column(
        enum_column_type(PeriodType, "candidate_period_type")
    )
    statement_type: Mapped[StatementType | None] = mapped_column(
        enum_column_type(StatementType, "candidate_statement_type")
    )
    statement_scope: Mapped[StatementScope | None] = mapped_column(
        enum_column_type(StatementScope, "candidate_statement_scope")
    )
    transformation: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)

    # Validation and review.
    issues: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    status: Mapped[CandidateStatus] = mapped_column(
        enum_column_type(CandidateStatus, "candidate_status"), index=True
    )
    approved_fact_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("financial_facts.id"), unique=True
    )
    reviewed_by: Mapped[str | None] = mapped_column(String(128))
    reviewed_at: Mapped[datetime | None]
    review_note: Mapped[str | None] = mapped_column(Text)

    review_events: Mapped[list["CandidateReviewEvent"]] = relationship(
        back_populates="candidate",
        order_by="CandidateReviewEvent.created_at",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        CheckConstraint("page_number IS NULL OR page_number >= 1", name="page_number_positive"),
        CheckConstraint(
            "(status = 'approved') = (approved_fact_id IS NOT NULL)",
            name="approved_iff_fact",
        ),
        CheckConstraint(
            "(status IN ('approved', 'rejected')) "
            "= (reviewed_by IS NOT NULL AND reviewed_at IS NOT NULL)",
            name="reviewed_iff_decided",
        ),
        CheckConstraint(
            "extraction_method <> 'ocr' OR extraction_confidence IS NOT NULL",
            name="ocr_has_confidence",
        ),
    )


class CandidateReviewEvent(Base, UUIDPrimaryKeyMixin, CreatedAtMixin):
    """Append-only audit log of review decisions and re-validations."""

    __tablename__ = "candidate_review_events"

    candidate_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("candidate_facts.id", ondelete="CASCADE"), index=True
    )
    batch_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("review_batches.id"), index=True)
    evidence: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    """Snapshot of what was decided on: source document, page, printed and normalized value."""
    action: Mapped[ReviewAction] = mapped_column(enum_column_type(ReviewAction, "review_action"))
    from_status: Mapped[CandidateStatus] = mapped_column(
        enum_column_type(CandidateStatus, "review_from_status")
    )
    to_status: Mapped[CandidateStatus] = mapped_column(
        enum_column_type(CandidateStatus, "review_to_status")
    )
    actor: Mapped[str] = mapped_column(String(128))
    note: Mapped[str] = mapped_column(Text)

    candidate: Mapped[CandidateFact] = relationship(back_populates="review_events")

    __table_args__ = (CheckConstraint("length(trim(note)) > 0", name="note_present"),)


class BatchDecision(StrEnum):
    APPROVE = "approve"
    REJECT = "reject"


class BatchStatus(StrEnum):
    PREVIEWED = "previewed"
    """Created and shown to the reviewer; nothing decided yet."""
    APPLIED = "applied"
    CANCELLED = "cancelled"


class ReviewBatch(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A previewed set of candidates and, once confirmed, the decision applied to all of them.

    The preview fixes the exact candidates and a fingerprint of each one's
    reviewable state; applying fails if any of them changed in the meantime.
    """

    __tablename__ = "review_batches"

    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id"), index=True)
    decision: Mapped[BatchDecision] = mapped_column(
        enum_column_type(BatchDecision, "batch_decision")
    )
    status: Mapped[BatchStatus] = mapped_column(enum_column_type(BatchStatus, "batch_status"))
    filters: Mapped[dict[str, Any]] = mapped_column(JSONB)
    acknowledged_warnings: Mapped[list[str]] = mapped_column(JSONB, default=list)
    item_count: Mapped[int]
    fingerprint: Mapped[str] = mapped_column(String(64))
    created_by: Mapped[str] = mapped_column(String(128))
    expires_at: Mapped[datetime]
    applied_by: Mapped[str | None] = mapped_column(String(128))
    applied_at: Mapped[datetime | None]
    note: Mapped[str | None] = mapped_column(Text)

    items: Mapped[list["ReviewBatchItem"]] = relationship(
        back_populates="batch", order_by="ReviewBatchItem.position", cascade="all, delete-orphan"
    )

    __table_args__ = (
        CheckConstraint("item_count >= 1", name="item_count_positive"),
        CheckConstraint("fingerprint ~ '^[0-9a-f]{64}$'", name="fingerprint_hex"),
        CheckConstraint(
            "(status = 'applied') = "
            "(applied_by IS NOT NULL AND applied_at IS NOT NULL AND note IS NOT NULL)",
            name="applied_iff_recorded",
        ),
        CheckConstraint(
            "decision = 'approve' OR acknowledged_warnings = '[]'::jsonb",
            name="warnings_only_for_approval",
        ),
    )


class ReviewBatchItem(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "review_batch_items"

    batch_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("review_batches.id", ondelete="CASCADE"), index=True
    )
    candidate_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("candidate_facts.id"), index=True)
    position: Mapped[int]
    fingerprint: Mapped[str] = mapped_column(String(64))

    batch: Mapped[ReviewBatch] = relationship(back_populates="items")

    __table_args__ = (
        UniqueConstraint("batch_id", "candidate_id", name="uq_review_batch_items_candidate"),
        UniqueConstraint("batch_id", "position", name="uq_review_batch_items_position"),
        CheckConstraint("fingerprint ~ '^[0-9a-f]{64}$'", name="fingerprint_hex"),
    )
