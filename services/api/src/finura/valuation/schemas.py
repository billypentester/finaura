import uuid
from datetime import date
from decimal import Decimal
from typing import Any

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from finura.calculations.definitions import MetricUnit
from finura.calculations.engine import MetricStatus
from finura.core.types import FinancialDecimal
from finura.financials.enums import PeriodType, StatementScope
from finura.valuation.intrinsic import Assumptions, Model, Scenario, ScenarioAssumptions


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


class ScenarioAssumptionsInput(BaseModel):
    """Rates as decimal fractions given as strings or integers (0.18 is 18%), never floats."""

    model_config = ConfigDict(extra="forbid")

    cost_of_equity: FinancialDecimal = Field(gt=0, lt=1)
    growth_rate: FinancialDecimal = Field(gt=-1, lt=1)
    terminal_growth_rate: FinancialDecimal = Field(gt=-1, lt=1)
    payout_ratio: FinancialDecimal = Field(gt=0, le=2)

    @model_validator(mode="after")
    def _terminal_growth_below_cost_of_equity(self) -> "ScenarioAssumptionsInput":
        if self.terminal_growth_rate >= self.cost_of_equity:
            raise ValueError("the terminal growth rate must be below the cost of equity")
        return self


class ScenariosInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bear: ScenarioAssumptionsInput | None = None
    base: ScenarioAssumptionsInput
    bull: ScenarioAssumptionsInput | None = None


class ModelAssumptions(BaseModel):
    """The owner's assumptions for one run; Finura has no defaults (decision of 2026-11-15)."""

    model_config = ConfigDict(extra="forbid")

    forecast_years: int = Field(ge=1, le=20)
    scenarios: ScenariosInput

    def to_assumptions(self) -> Assumptions:
        entered = {
            Scenario.BEAR: self.scenarios.bear,
            Scenario.BASE: self.scenarios.base,
            Scenario.BULL: self.scenarios.bull,
        }
        return Assumptions(
            forecast_years=self.forecast_years,
            scenarios={
                scenario: ScenarioAssumptions(
                    cost_of_equity=a.cost_of_equity,
                    growth_rate=a.growth_rate,
                    terminal_growth_rate=a.terminal_growth_rate,
                    payout_ratio=a.payout_ratio,
                )
                for scenario, a in entered.items()
                if a is not None
            },
        )


class ValuationModelRunCreate(ModelAssumptions):
    note: str | None = Field(default=None, max_length=2000)
    """Why these assumptions; stored with the run, not part of its fingerprint."""


class ModelBreakdownRead(BaseModel):
    base: Decimal
    present_value_forecast: Decimal
    present_value_terminal: Decimal
    equity_value: Decimal | None


class ModelValueRead(BaseModel):
    model: Model
    scenario: Scenario
    name: str
    formula: str
    status: MetricStatus
    period_type: PeriodType | None
    period_start: date | None
    period_end: date | None
    """The period of the free cash flow or EPS the model grows."""
    value_per_share: Decimal | None
    difference_to_price: Decimal | None
    """Value per share / price - 1: positive when the value is above the price."""
    breakdown: ModelBreakdownRead | None
    reason_code: str | None
    reason: str | None
    provisional: bool
    inputs: list[dict[str, Any]]


class SensitivityRead(BaseModel):
    model: Model
    cost_of_equity: list[Decimal]
    terminal_growth_rate: list[Decimal]
    values: list[list[Decimal | None]]
    """Rows follow ``cost_of_equity``, columns ``terminal_growth_rate``."""


class ValuationModelRunRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    company_id: uuid.UUID
    statement_scope: StatementScope
    model_version: str
    input_fingerprint: str
    price_date: date
    price: Decimal
    currency: str
    price_source: str
    assumptions: ModelAssumptions
    note: str | None
    computed_count: int
    blocked_count: int
    provisional_count: int
    created_by: str
    created_at: AwareDatetime
    results: list[ModelValueRead]
    sensitivities: list[SensitivityRead]


class ValuationModelStatusRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    latest_run: ValuationModelRunRead | None
    latest_is_current: bool
    """The latest run used the current price, inputs and model version."""
