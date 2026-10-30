import uuid
from datetime import date
from decimal import Decimal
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
from finura.evidence.enums import EvidenceStatus
from finura.financials.enums import (
    ExtractionMethod,
    FactUnit,
    PeriodType,
    StatementScope,
    StatementType,
)

FACT_IDENTITY_CONSTRAINT = "uq_financial_facts_identity"


class FinancialFact(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A single reported value with full provenance.

    The reported value is kept verbatim (``original_value`` with
    ``original_scale``) next to the exact normalized value, so every
    transformation can be audited. Only ``validation_status`` changes after
    insert; each change is recorded in ``fact_verification_events``.
    """

    __tablename__ = "financial_facts"

    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id"), index=True)
    concept: Mapped[str] = mapped_column(String(128), index=True)
    original_label: Mapped[str] = mapped_column(Text)
    original_value: Mapped[str] = mapped_column(String(64))
    original_scale: Mapped[Decimal] = mapped_column(Numeric)
    normalized_value: Mapped[Decimal] = mapped_column(Numeric)
    currency: Mapped[str | None] = mapped_column(String(3))
    unit: Mapped[FactUnit] = mapped_column(enum_column_type(FactUnit, "fact_unit"))
    period_start: Mapped[date | None]
    period_end: Mapped[date]
    period_type: Mapped[PeriodType] = mapped_column(enum_column_type(PeriodType, "period_type"))
    statement_type: Mapped[StatementType] = mapped_column(
        enum_column_type(StatementType, "statement_type")
    )
    statement_scope: Mapped[StatementScope] = mapped_column(
        enum_column_type(StatementScope, "statement_scope")
    )
    source_document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("source_documents.id"), index=True
    )
    page_number: Mapped[int | None]
    table_reference: Mapped[str | None] = mapped_column(String(256))
    extraction_method: Mapped[ExtractionMethod] = mapped_column(
        enum_column_type(ExtractionMethod, "extraction_method")
    )
    extraction_confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    validation_status: Mapped[EvidenceStatus] = mapped_column(
        enum_column_type(EvidenceStatus, "fact_validation_status"), index=True
    )
    restates_fact_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("financial_facts.id"))
    transformation: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)

    verification_events: Mapped[list["FactVerificationEvent"]] = relationship(
        back_populates="fact",
        order_by="FactVerificationEvent.created_at",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        UniqueConstraint(
            "company_id",
            "concept",
            "statement_type",
            "statement_scope",
            "period_type",
            "period_start",
            "period_end",
            "source_document_id",
            name=FACT_IDENTITY_CONSTRAINT,
            postgresql_nulls_not_distinct=True,
        ),
        CheckConstraint("concept ~ '^[a-z][a-z0-9_]*(\\.[a-z][a-z0-9_]*)*$'", name="concept_key"),
        CheckConstraint("length(trim(original_value)) > 0", name="original_value_present"),
        CheckConstraint("original_scale > 0", name="original_scale_positive"),
        CheckConstraint(
            "(period_type = 'instant') = (period_start IS NULL)", name="instant_has_no_start"
        ),
        CheckConstraint("period_start IS NULL OR period_start < period_end", name="period_order"),
        CheckConstraint(
            "(unit IN ('monetary', 'monetary_per_share')) = (currency IS NOT NULL)",
            name="currency_matches_unit",
        ),
        CheckConstraint("currency IS NULL OR currency ~ '^[A-Z]{3}$'", name="currency_iso"),
        CheckConstraint("page_number IS NULL OR page_number >= 1", name="page_number_positive"),
        CheckConstraint(
            "extraction_confidence IS NULL OR extraction_confidence BETWEEN 0 AND 1",
            name="confidence_range",
        ),
        CheckConstraint(
            "restates_fact_id IS NULL OR restates_fact_id <> id", name="no_self_restatement"
        ),
    )


class FactVerificationEvent(Base, UUIDPrimaryKeyMixin, CreatedAtMixin):
    """Append-only history of a fact's validation status."""

    __tablename__ = "fact_verification_events"

    fact_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("financial_facts.id", ondelete="CASCADE"), index=True
    )
    from_status: Mapped[EvidenceStatus | None] = mapped_column(
        enum_column_type(EvidenceStatus, "event_from_status")
    )
    to_status: Mapped[EvidenceStatus] = mapped_column(
        enum_column_type(EvidenceStatus, "event_to_status")
    )
    reason: Mapped[str] = mapped_column(Text)
    actor: Mapped[str] = mapped_column(String(128))

    fact: Mapped[FinancialFact] = relationship(back_populates="verification_events")

    __table_args__ = (
        CheckConstraint("length(trim(reason)) > 0", name="reason_present"),
        CheckConstraint("from_status IS NULL OR from_status <> to_status", name="status_changes"),
    )
