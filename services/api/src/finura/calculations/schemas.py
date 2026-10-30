import uuid
from datetime import date
from decimal import Decimal
from typing import Any

from pydantic import AwareDatetime, BaseModel, ConfigDict

from finura.calculations.definitions import MetricUnit
from finura.calculations.engine import MetricStatus
from finura.financials.enums import PeriodType, StatementScope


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
    inputs: list[dict[str, Any]]


class CalculationRunRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    company_id: uuid.UUID
    statement_scope: StatementScope
    calculation_version: str
    input_fingerprint: str
    fact_count: int
    computed_count: int
    blocked_count: int
    created_by: str
    created_at: AwareDatetime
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
    latest_run: CalculationRunRead | None
    latest_is_current: bool
