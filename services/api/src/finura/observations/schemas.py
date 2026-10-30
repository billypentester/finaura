from datetime import date
from decimal import Decimal
from typing import Self

from pydantic import AwareDatetime, BaseModel, ConfigDict

from finura.financials.enums import FactUnit, PeriodType, StatementScope
from finura.observations.types import CheckStatus


class ObservationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    source: str
    source_field: str
    source_label: str
    concept: str | None
    statement_scope: StatementScope | None
    period_type: PeriodType
    period_start: date | None
    period_end: date
    fiscal_label: str
    value: Decimal
    unit: FactUnit
    currency: str | None
    precision: Decimal
    note: str | None
    source_url: str
    retrieved_at: AwareDatetime

    @classmethod
    def from_row(cls, observation: object, source_code: str, **extra: object) -> Self:
        """From a stored observation and its source's code (the row has only the source id)."""
        columns = {
            name: getattr(observation, name)
            for name in ObservationRead.model_fields
            if name != "source"
        }
        return cls.model_validate({**columns, "source": source_code, **extra})


class ObservationList(BaseModel):
    symbol: str
    items: list[ObservationRead]


class ObservationRefreshRead(BaseModel):
    source: str
    symbol: str
    source_url: str
    retrieved_at: AwareDatetime
    received: int
    mapped: int
    inserted: int
    updated: int
    unchanged: int
    inconsistent: list[str]


class ExternalCheckRead(BaseModel):
    """A third-party figure for the same item and period, compared with ours."""

    model_config = ConfigDict(from_attributes=True)

    source: str
    attribution: str | None
    label: str
    fiscal_label: str
    value: Decimal
    precision: Decimal
    status: CheckStatus
    difference: Decimal
    note: str | None
    retrieved_at: AwareDatetime
    source_url: str
