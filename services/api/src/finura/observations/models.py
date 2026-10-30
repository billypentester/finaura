import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import CheckConstraint, ForeignKey, Numeric, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from finura.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, enum_column_type
from finura.financials.enums import FactUnit, PeriodType, StatementScope


class ExternalObservation(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A value a third-party source reports for a company, kept apart from facts.

    Observations corroborate or contradict facts read from the company's own
    documents, and stand in for them only where no official figure exists,
    labelled as third-party data. ``precision`` is the rounding unit of the
    source's figure (PKR 1,000,000 for values reported in millions), so a
    comparison never claims more agreement than the source can show.
    """

    __tablename__ = "external_observations"

    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id"), index=True)
    source_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sources.id"), index=True)
    source_field: Mapped[str] = mapped_column(String(64))
    """The source's own name for the item, e.g. ``balanceSheets.total_equity``."""
    source_label: Mapped[str] = mapped_column(String(256))
    concept: Mapped[str | None] = mapped_column(String(128), index=True)
    """Our concept, when the item maps to one unambiguously."""
    statement_scope: Mapped[StatementScope | None] = mapped_column(
        enum_column_type(StatementScope, "statement_scope")
    )
    """``None`` when the source does not say (vendors often do not)."""
    period_type: Mapped[PeriodType] = mapped_column(enum_column_type(PeriodType, "period_type"))
    period_start: Mapped[date | None]
    period_end: Mapped[date]
    fiscal_label: Mapped[str] = mapped_column(String(32))
    """The period as the source names it, e.g. ``FY2026 Q1``."""
    value: Mapped[Decimal] = mapped_column(Numeric)
    unit: Mapped[FactUnit] = mapped_column(enum_column_type(FactUnit, "fact_unit"))
    currency: Mapped[str | None] = mapped_column(String(3))
    precision: Mapped[Decimal] = mapped_column(Numeric)
    note: Mapped[str | None] = mapped_column(Text)
    """Known definitional differences, shown with every comparison."""
    source_url: Mapped[str] = mapped_column(String(2048))
    retrieved_at: Mapped[datetime]
    raw: Mapped[dict[str, Any]] = mapped_column(JSONB)

    __table_args__ = (
        UniqueConstraint(
            "company_id",
            "source_id",
            "source_field",
            "period_type",
            "period_end",
            name="uq_external_observations_item",
        ),
        CheckConstraint("precision > 0", name="precision_positive"),
        CheckConstraint(
            "(period_type = 'instant') = (period_start IS NULL)", name="period_start_iff_duration"
        ),
        CheckConstraint("currency IS NULL OR currency ~ '^[A-Z]{3}$'", name="currency_iso"),
    )
