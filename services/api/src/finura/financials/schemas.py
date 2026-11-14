"""Pydantic contract for financial facts.

These rules mirror the database CHECK constraints in ``financials.models`` so
invalid facts are rejected with a clear message before they reach the database,
and the database still refuses them if a caller bypasses this layer.
"""

import uuid
from datetime import date
from decimal import Decimal
from typing import Annotated, Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, model_validator

from finura.core.types import FinancialDecimal
from finura.evidence.enums import EvidenceStatus
from finura.financials.enums import (
    MONETARY_UNITS,
    ExtractionMethod,
    FactUnit,
    PeriodType,
    StatementScope,
    StatementType,
)
from finura.financials.fiscal import Frequency
from finura.financials.statements import Emphasis, StatementKind
from finura.observations.schemas import ExternalCheckRead, ObservationRead

ConceptKey = Annotated[
    str, StringConstraints(pattern=r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)*$", max_length=128)
]
CurrencyCode = Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")]

# Inclusive day-count bounds for each duration period type. They tolerate
# month-length differences but refuse e.g. a 9-month figure labelled a quarter,
# which is how cumulative results get double-counted.
PERIOD_DAY_BOUNDS: dict[PeriodType, tuple[int, int]] = {
    PeriodType.QUARTER: (80, 100),
    PeriodType.YEAR_TO_DATE: (150, 300),
    PeriodType.ANNUAL: (350, 380),
}


class TransformationStep(BaseModel):
    """One auditable step between the reported value and the normalized value."""

    model_config = ConfigDict(frozen=True)

    operation: Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]*$", max_length=64)]
    description: Annotated[str, StringConstraints(min_length=1, max_length=500)]


class FinancialFactCreate(BaseModel):
    model_config = ConfigDict(frozen=True)

    company_id: uuid.UUID
    concept: ConceptKey
    original_label: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    original_value: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)
    ]
    original_scale: FinancialDecimal = Field(gt=0)
    normalized_value: FinancialDecimal
    currency: CurrencyCode | None
    unit: FactUnit
    period_start: date | None
    period_end: date
    period_type: PeriodType
    statement_type: StatementType
    statement_scope: StatementScope
    source_document_id: uuid.UUID
    page_number: int | None = Field(default=None, ge=1)
    table_reference: Annotated[str, StringConstraints(max_length=256)] | None = None
    extraction_method: ExtractionMethod
    extraction_confidence: FinancialDecimal | None = Field(default=None, ge=0, le=1)
    restates_fact_id: uuid.UUID | None = None
    transformation: tuple[TransformationStep, ...] = ()

    @model_validator(mode="after")
    def _check_period(self) -> Self:
        if self.period_type is PeriodType.INSTANT:
            if self.period_start is not None:
                raise ValueError("instant facts must not have a period_start")
            return self
        if self.period_start is None:
            raise ValueError(f"{self.period_type.value} facts require a period_start")
        if self.period_start >= self.period_end:
            raise ValueError("period_start must be before period_end")
        # Inclusive day count: 1 Jan to 31 Mar is 90 days.
        days = (self.period_end - self.period_start).days + 1
        low, high = PERIOD_DAY_BOUNDS[self.period_type]
        if not low <= days <= high:
            raise ValueError(
                f"a {self.period_type.value} period must span {low}-{high} days, got {days}"
            )
        return self

    @model_validator(mode="after")
    def _check_currency(self) -> Self:
        if self.unit in MONETARY_UNITS and self.currency is None:
            raise ValueError(f"unit {self.unit.value} requires a currency")
        if self.unit not in MONETARY_UNITS and self.currency is not None:
            raise ValueError(f"unit {self.unit.value} must not have a currency")
        return self

    @model_validator(mode="after")
    def _check_ocr_confidence(self) -> Self:
        if self.extraction_method is ExtractionMethod.OCR and self.extraction_confidence is None:
            raise ValueError("OCR-extracted facts must record an extraction_confidence")
        return self


class FactVerificationEventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    from_status: EvidenceStatus | None
    to_status: EvidenceStatus
    reason: str
    actor: str
    created_at: AwareDatetime


class FinancialFactRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    company_id: uuid.UUID
    concept: str
    original_label: str
    original_value: str
    original_scale: Decimal
    normalized_value: Decimal
    currency: str | None
    unit: FactUnit
    period_start: date | None
    period_end: date
    period_type: PeriodType
    statement_type: StatementType
    statement_scope: StatementScope
    source_document_id: uuid.UUID
    page_number: int | None
    table_reference: str | None
    extraction_method: ExtractionMethod
    extraction_confidence: Decimal | None
    validation_status: EvidenceStatus
    restates_fact_id: uuid.UUID | None
    transformation: list[TransformationStep]
    created_at: AwareDatetime
    external_checks: list[ExternalCheckRead] = []
    """Third-party figures for the same item and period (filled by list endpoints)."""
    verification_history: list[FactVerificationEventRead] = []
    """Who changed the fact's status and why, oldest first (filled by list endpoints)."""


class ColumnRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    label: str
    """Fiscal name: "FY2026", "FY2026 Q1", "FY2026 9M"."""
    period_type: PeriodType
    period_start: date | None
    period_end: date


class ThirdPartyValueRead(ObservationRead):
    scope_confirmed: bool
    """False when the source's statement scope for the company is not yet evident."""


class StatementCellRead(BaseModel):
    value: Decimal
    unit: FactUnit
    fact: FinancialFactRead | None = None
    """The verified fact shown, when there is one."""
    third_party: ThirdPartyValueRead | None = None
    """Otherwise, the third-party figure standing in for it."""


class StatementLineRead(BaseModel):
    key: str
    label: str
    concepts: list[str]
    emphasis: Emphasis
    cells: list[StatementCellRead | None]
    """One per column; null when neither a fact nor a third-party figure exists."""


class StatementSectionRead(BaseModel):
    title: str | None
    lines: list[StatementLineRead]


class StatementRead(BaseModel):
    symbol: str
    statement: StatementKind
    title: str
    statement_scope: StatementScope
    frequency: Frequency
    currency: str
    columns: list[ColumnRead]
    sections: list[StatementSectionRead]
