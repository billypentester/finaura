import uuid
from datetime import date
from decimal import Decimal
from typing import Any

from pydantic import AwareDatetime, BaseModel, ConfigDict

from finura.calculations.definitions import MetricUnit
from finura.calculations.engine import MetricStatus
from finura.financials.enums import PeriodType, StatementScope
from finura.financials.fiscal import Frequency
from finura.financials.schemas import ColumnRead


class MetricValueRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    metric_key: str
    name: str
    category: str
    unit: MetricUnit
    formula: str
    status: MetricStatus
    period_type: PeriodType | None
    period_start: date | None
    period_end: date | None
    value: Decimal | None
    currency: str | None
    reason_code: str | None
    reason: str | None
    provisional: bool
    """Computed with a third-party figure in place of a verified fact (listed in ``inputs``)."""
    inputs: list[dict[str, Any]]


class CalculationRunSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    company_id: uuid.UUID
    statement_scope: StatementScope
    calculation_version: str
    input_fingerprint: str
    fact_count: int
    computed_count: int
    blocked_count: int
    provisional_count: int
    """Computed values that used a third-party figure (included in ``computed_count``)."""
    created_by: str
    created_at: AwareDatetime


class CalculationRunRead(CalculationRunSummary):
    values: list[MetricValueRead]


class MetricDefinitionRead(BaseModel):
    key: str
    name: str
    category: str
    unit: MetricUnit
    formula: str
    basis: str | None
    note: str | None


class CalculationStatusRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    fact_count: int
    latest_period_end: date | None
    latest_run: CalculationRunRead | None
    latest_is_current: bool


class MetricRowRead(BaseModel):
    key: str
    name: str
    unit: MetricUnit
    formula: str
    cells: list[MetricValueRead | None]
    """One per column; null when the run has no value for that period."""
    reason: str | None


class MetricCategoryRead(BaseModel):
    category: str
    rows: list[MetricRowRead]


class MetricTableRead(BaseModel):
    symbol: str
    statement_scope: StatementScope
    frequency: Frequency
    fact_count: int
    latest_run: CalculationRunSummary | None
    latest_is_current: bool
    columns: list[ColumnRead]
    categories: list[MetricCategoryRead]
