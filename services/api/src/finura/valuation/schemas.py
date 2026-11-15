import uuid
from datetime import date
from decimal import Decimal
from typing import Any

from pydantic import AwareDatetime, BaseModel, ConfigDict

from finura.calculations.definitions import MetricUnit
from finura.calculations.engine import MetricStatus
from finura.financials.enums import PeriodType, StatementScope


class ValuationDividendRead(BaseModel):
    event_id: uuid.UUID
    ex_date: date
    dividend_per_share: Decimal
    source: str


class ValuationValueRead(BaseModel):
    key: str
    name: str
    unit: MetricUnit
    formula: str
    status: MetricStatus
    period_type: PeriodType | None
    period_start: date | None
    period_end: date | None
    """The period of the financial inputs; the price date is the run's."""
    value: Decimal | None
    reason_code: str | None
    reason: str | None
    provisional: bool
    """Computed with a third-party figure or third-party dividends."""
    inputs: list[dict[str, Any]]
    """Financial inputs, as in a calculation run."""
    dividends: list[ValuationDividendRead]


class ValuationRunRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    company_id: uuid.UUID
    statement_scope: StatementScope
    valuation_version: str
    input_fingerprint: str
    price_date: date
    price: Decimal
    currency: str
    price_source: str
    computed_count: int
    blocked_count: int
    provisional_count: int
    created_by: str
    created_at: AwareDatetime
    results: list[ValuationValueRead]


class ValuationStatusRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    latest_run: ValuationRunRead | None
    latest_is_current: bool
