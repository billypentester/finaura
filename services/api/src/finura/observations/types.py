"""What a source adapter returns: values as the source reports them."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from finura.core.errors import UpstreamError
from finura.financials.enums import FactUnit, StatementScope


class ExternalDataError(UpstreamError):
    """A third-party source could not be read. The message is safe to show users."""

    code = "external_data_unavailable"


class CheckStatus(StrEnum):
    """How a third-party figure compares with ours."""

    AGREES = "agrees"
    DIFFERS = "differs"
    OTHER_SCOPE = "other_scope"
    """The source's figure matches the other statement scope, not this one."""


class PeriodKind(StrEnum):
    DURATION = "duration"
    INSTANT = "instant"


@dataclass(frozen=True)
class ReportedValue:
    field: str
    """The source's own name for the item."""
    label: str
    concept: str | None
    kind: PeriodKind
    fiscal_year: int
    fiscal_period: str
    """``Q1``…``Q4`` for a quarter, ``FY`` for a whole year."""
    value: Decimal
    unit: FactUnit
    precision: Decimal
    note: str | None
    scope: StatementScope | None = None
    """The statement scope, when the source states it."""


@dataclass(frozen=True)
class SourcePage:
    source_code: str
    symbol: str
    url: str
    retrieved_at: datetime
    values: tuple[ReportedValue, ...]
