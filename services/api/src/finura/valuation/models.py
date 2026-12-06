"""Stored valuation runs.

A run is fixed by its inputs: one final share price, the calculation inputs
of one company and statement scope, the dividends used and the face value
(fingerprinted), and the valuation version. Repeating a run with the same
inputs returns the stored run instead of creating a new one.
"""

import uuid
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import CheckConstraint, ForeignKey, Numeric, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from finura.db.base import Base, CreatedAtMixin, UUIDPrimaryKeyMixin, enum_column_type
from finura.financials.enums import StatementScope


class ValuationRun(Base, UUIDPrimaryKeyMixin, CreatedAtMixin):
    __tablename__ = "valuation_runs"

    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id"), index=True)
    statement_scope: Mapped[StatementScope] = mapped_column(
        enum_column_type(StatementScope, "valuation_scope")
    )
    valuation_version: Mapped[str] = mapped_column(String(32))
    input_fingerprint: Mapped[str] = mapped_column(String(64))
    price_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("market_prices.id"))
    price_date: Mapped[date]
    price: Mapped[Decimal] = mapped_column(Numeric)
    currency: Mapped[str] = mapped_column(String(3))
    price_source: Mapped[str] = mapped_column(String(64))
    computed_count: Mapped[int]
    blocked_count: Mapped[int]
    provisional_count: Mapped[int]
    """Computed values that used a third-party input (included in ``computed_count``)."""
    created_by: Mapped[str] = mapped_column(String(128))
    results: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    """One entry per multiple: value or blocked reason, inputs, and whether provisional."""

    __table_args__ = (
        UniqueConstraint(
            "company_id",
            "statement_scope",
            "valuation_version",
            "input_fingerprint",
            name="uq_valuation_runs_inputs",
        ),
        CheckConstraint("input_fingerprint ~ '^[0-9a-f]{64}$'", name="fingerprint_hex"),
        CheckConstraint("price > 0", name="price_positive"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="currency_iso"),
        CheckConstraint(
            "computed_count >= 0 AND blocked_count >= 0 "
            "AND provisional_count BETWEEN 0 AND computed_count",
            name="counts_valid",
        ),
    )


class ValuationModelRun(Base, UUIDPrimaryKeyMixin, CreatedAtMixin):
    """A discounted cash flow and dividend discount valuation with the owner's assumptions.

    Fixed by its inputs as a multiples run is, plus the assumptions entered for
    it: the same price, inputs and assumptions return the stored run.
    """

    __tablename__ = "valuation_model_runs"

    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id"), index=True)
    statement_scope: Mapped[StatementScope] = mapped_column(
        enum_column_type(StatementScope, "valuation_model_scope")
    )
    model_version: Mapped[str] = mapped_column(String(32))
    input_fingerprint: Mapped[str] = mapped_column(String(64))
    price_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("market_prices.id"))
    price_date: Mapped[date]
    price: Mapped[Decimal] = mapped_column(Numeric)
    currency: Mapped[str] = mapped_column(String(3))
    price_source: Mapped[str] = mapped_column(String(64))
    assumptions: Mapped[dict[str, Any]] = mapped_column(JSONB)
    """As entered: forecast years and, per scenario, rates as decimal strings."""
    note: Mapped[str | None] = mapped_column(Text)
    """The owner's reasoning for the assumptions (not part of the fingerprint)."""
    computed_count: Mapped[int]
    blocked_count: Mapped[int]
    provisional_count: Mapped[int]
    """The counts are of the models' values: alternative free cash flow bases are left out."""
    created_by: Mapped[str] = mapped_column(String(128))
    results: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    """One entry per model and scenario: value per share or blocked reason, and inputs.
    Since dcf-base-0.1.0 the discounted cash flow has one per free cash flow base too,
    with the base's workings (``base_method``, ``primary``, ``fcf_base``), and every entry
    its model's fingerprint (``model_fingerprint``)."""
    sensitivities: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    """Per model (and free cash flow base): base-case value per share by cost of equity and
    terminal growth."""

    __table_args__ = (
        UniqueConstraint(
            "company_id",
            "statement_scope",
            "model_version",
            "input_fingerprint",
            name="uq_valuation_model_runs_inputs",
        ),
        CheckConstraint("input_fingerprint ~ '^[0-9a-f]{64}$'", name="fingerprint_hex"),
        CheckConstraint("price > 0", name="price_positive"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="currency_iso"),
        CheckConstraint(
            "computed_count >= 0 AND blocked_count >= 0 "
            "AND provisional_count BETWEEN 0 AND computed_count",
            name="counts_valid",
        ),
    )
