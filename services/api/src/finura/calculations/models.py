"""Stored calculation runs.

A run is fixed by its inputs: the verified facts of one company and one
statement scope, and any third-party figures standing in for missing ones
(fingerprinted), and the calculation version. Repeating a run
with the same inputs returns the stored run instead of creating a new one.
"""

import uuid
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    false,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from finura.calculations.definitions import MetricUnit
from finura.calculations.engine import MetricStatus
from finura.db.base import Base, CreatedAtMixin, UUIDPrimaryKeyMixin, enum_column_type
from finura.financials.enums import PeriodType, StatementScope


class CalculationRun(Base, UUIDPrimaryKeyMixin, CreatedAtMixin):
    __tablename__ = "calculation_runs"

    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id"), index=True)
    statement_scope: Mapped[StatementScope] = mapped_column(
        enum_column_type(StatementScope, "calculation_scope")
    )
    calculation_version: Mapped[str] = mapped_column(String(32))
    input_fingerprint: Mapped[str] = mapped_column(String(64))
    fact_count: Mapped[int]
    computed_count: Mapped[int]
    blocked_count: Mapped[int]
    provisional_count: Mapped[int] = mapped_column(server_default="0")
    """Computed values that used a third-party figure (included in ``computed_count``)."""
    created_by: Mapped[str] = mapped_column(String(128))

    values: Mapped[list["MetricValue"]] = relationship(
        back_populates="run",
        order_by="MetricValue.position",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        UniqueConstraint(
            "company_id",
            "statement_scope",
            "calculation_version",
            "input_fingerprint",
            name="uq_calculation_runs_inputs",
        ),
        CheckConstraint("input_fingerprint ~ '^[0-9a-f]{64}$'", name="fingerprint_hex"),
        CheckConstraint(
            "fact_count >= 0 AND computed_count >= 0 AND blocked_count >= 0 "
            "AND provisional_count BETWEEN 0 AND computed_count",
            name="counts_non_negative",
        ),
    )


class MetricValue(Base, UUIDPrimaryKeyMixin):
    """One metric for one period: a value with its inputs, or the reason there is none."""

    __tablename__ = "metric_values"

    run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("calculation_runs.id", ondelete="CASCADE"), index=True
    )
    position: Mapped[int]
    metric_key: Mapped[str] = mapped_column(String(96), index=True)
    name: Mapped[str] = mapped_column(String(256))
    category: Mapped[str] = mapped_column(String(32))
    unit: Mapped[MetricUnit] = mapped_column(enum_column_type(MetricUnit, "metric_unit"))
    formula: Mapped[str] = mapped_column(Text)
    status: Mapped[MetricStatus] = mapped_column(enum_column_type(MetricStatus, "metric_status"))
    period_type: Mapped[PeriodType | None] = mapped_column(
        enum_column_type(PeriodType, "metric_period_type")
    )
    period_start: Mapped[date | None]
    period_end: Mapped[date | None]
    value: Mapped[Decimal | None] = mapped_column(Numeric)
    currency: Mapped[str | None] = mapped_column(String(3))
    reason_code: Mapped[str | None] = mapped_column(String(64))
    reason: Mapped[str | None] = mapped_column(Text)
    provisional: Mapped[bool] = mapped_column(server_default=false())
    """Computed with a third-party figure in place of a verified fact; see ``inputs``."""
    inputs: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)

    run: Mapped[CalculationRun] = relationship(back_populates="values")

    __table_args__ = (
        UniqueConstraint("run_id", "position", name="uq_metric_values_position"),
        CheckConstraint("(status = 'computed') = (value IS NOT NULL)", name="value_iff_computed"),
        CheckConstraint(
            "(status = 'computed') = (reason_code IS NULL)", name="reason_iff_not_computed"
        ),
        CheckConstraint(
            "(unit = 'monetary') OR currency IS NULL", name="currency_only_for_amounts"
        ),
        CheckConstraint(
            "status <> 'computed' OR jsonb_array_length(inputs) > 0",
            name="computed_has_inputs",
        ),
        CheckConstraint("status = 'computed' OR NOT provisional", name="provisional_if_computed"),
    )
