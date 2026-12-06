"""The company brief: one company's verified record in a fixed, machine-readable shape."""

import uuid
from datetime import date
from decimal import Decimal
from enum import StrEnum

from pydantic import AwareDatetime, BaseModel, model_validator

from finura.calculations.definitions import Category, MetricUnit
from finura.calculations.engine import MetricStatus
from finura.dividends.schemas import DividendAnalysisRead, DividendRead
from finura.financials.enums import FactUnit, PeriodType, StatementScope
from finura.financials.fiscal import Frequency
from finura.financials.schemas import ColumnRead
from finura.financials.statements import Emphasis, StatementKind
from finura.valuation.fcf import BaseMethod
from finura.valuation.intrinsic import Model, Scenario
from finura.valuation.schemas import (
    FcfBaseRead,
    ModelBreakdownRead,
    ModelRunAssumptionsRead,
    ModelStalenessRead,
    SensitivityRead,
)


class ScopeBasis(StrEnum):
    REQUESTED = "requested"
    LATEST_VERIFIED = "latest_verified"
    """No scope was asked for: the one whose verified facts reach the latest period, then the
    one with more of them (consolidated when equal)."""


class ValueBasis(StrEnum):
    VERIFIED = "verified"
    """A fact read from a company document and approved."""
    THIRD_PARTY = "third_party"
    """A vendor figure standing in where no verified fact exists."""


class BriefCompany(BaseModel):
    symbol: str
    name: str
    sector_code: str
    sector_name: str
    fiscal_year_end_month: int
    reporting_currency: str
    face_value: Decimal | None


class BriefCoverage(BaseModel):
    verified_facts: int
    latest_period_end: date | None
    """The latest period end of any verified fact in the scope."""
    pending_review: int
    """Extracted values in the scope awaiting a decision; never used in the brief."""
    blocked: int
    documents: int


class BriefPrice(BaseModel):
    trade_date: date
    price: Decimal
    currency: str
    source: str


class BriefValue(BaseModel):
    value: Decimal
    unit: FactUnit
    basis: ValueBasis
    fact_id: uuid.UUID | None
    document_id: uuid.UUID | None
    page_number: int | None
    source: str | None
    """The third-party source code; null for verified facts."""
    scope_confirmed: bool | None
    """Third-party only: the source is known to report this statement scope."""


class BriefLine(BaseModel):
    key: str
    label: str
    section: str | None
    emphasis: Emphasis
    values: list[BriefValue | None]
    """One per column; null when neither a fact nor a third-party figure exists."""


class BriefStatement(BaseModel):
    statement: StatementKind
    title: str
    frequency: Frequency
    columns: list[ColumnRead]
    lines: list[BriefLine]


class BriefMetric(BaseModel):
    key: str
    name: str
    category: Category
    unit: MetricUnit
    period_type: PeriodType | None
    period_start: date | None
    period_end: date
    period_label: str
    value: Decimal
    provisional: bool


class BriefMetrics(BaseModel):
    run_id: uuid.UUID
    calculation_version: str
    created_at: AwareDatetime
    latest_is_current: bool
    items: list[BriefMetric]
    """Each metric's computed value for its most recent period."""


class BriefValuationItem(BaseModel):
    key: str
    name: str
    unit: MetricUnit
    status: MetricStatus
    value: Decimal | None
    reason: str | None
    provisional: bool
    period_type: PeriodType | None
    period_start: date | None
    period_end: date | None
    """The period of the financial inputs (the price date is the run's)."""
    period_label: str | None
    """That period as analysts name it: "FY2025", "12 months to 2026-03-31", "at 2026-03-31"."""


class BriefValuation(BaseModel):
    run_id: uuid.UUID
    valuation_version: str
    price_date: date
    price: Decimal
    latest_is_current: bool
    items: list[BriefValuationItem]


class BriefValuationYear(BaseModel):
    """The company's multiples at a past fiscal year end, from inputs dated by then."""

    fiscal_year: str
    period_end: date
    price_date: date
    price: Decimal
    items: list[BriefValuationItem]


class BriefPeer(BaseModel):
    """A company of the same sector, in the scope with more verified facts."""

    symbol: str
    name: str
    statement_scope: StatementScope
    valuation: BriefValuation | None
    """Its latest stored valuation run; null when it has none."""


class BriefModelInput(BaseModel):
    """A figure a model's base is built from, as the run stored it."""

    concept: str
    unit: FactUnit
    value: Decimal
    period_type: PeriodType
    period_start: date | None
    period_end: date
    period_label: str
    derived_from: str | None
    third_party_sources: list[str]
    """Empty for a verified fact."""


class BriefModelValue(BaseModel):
    model: Model
    scenario: Scenario
    name: str
    status: MetricStatus
    value_per_share: Decimal | None
    difference_to_price: Decimal | None
    """Value per share over the run's price, minus 1: 0.32 is 32% above the price."""
    reason: str | None
    provisional: bool
    period_type: PeriodType | None
    period_start: date | None
    period_end: date | None
    """The period of the free cash flow or EPS the model grows."""
    period_label: str | None
    """For a free cash flow base, the periods it covers ("FY2023 to FY2025")."""
    breakdown: ModelBreakdownRead | None
    """The base and the present values of the forecast years and of the terminal value."""
    inputs: list[BriefModelInput]
    base_method: BaseMethod | None = None
    """Discounted cash flow only: the free cash flow base valued."""
    primary: bool = True
    """The model's value; ``False`` for an alternative free cash flow base (comparison only)."""
    fcf_base: FcfBaseRead | None = None
    """How the free cash flow base was worked out, its checks and why it is (not) primary;
    ``None`` for a run made before dcf-base-0.1.0."""

    @model_validator(mode="after")
    def _dcf_base_before_variants(self) -> "BriefModelValue":
        if self.model is Model.DCF and self.base_method is None:
            self.base_method = BaseMethod.LAST_FISCAL_YEAR
        return self


class BriefValuationModels(BaseModel):
    run_id: uuid.UUID
    model_version: str
    price_date: date
    price: Decimal
    latest_is_current: bool
    stale_reasons: list[ModelStalenessRead]
    """Why the run is out of date, per model (a payout change leaves the cash flow current)."""
    assumptions: ModelRunAssumptionsRead
    """The run's: the market defaults or the owner's own, with where the payout came from."""
    note: str | None
    """Free text stored with the run; the assumptions are what the run used."""
    items: list[BriefModelValue]
    sensitivities: list[SensitivityRead]
    """The base case's value per share around its cost of equity and terminal growth."""


class CaveatCode(StrEnum):
    NO_VERIFIED_FACTS = "no_verified_facts"
    VALUES_PENDING_REVIEW = "values_pending_review"
    STATEMENT_WITHOUT_FIGURES = "statement_without_figures"
    THIRD_PARTY_FIGURES = "third_party_figures"
    NO_CALCULATION_RUN = "no_calculation_run"
    CALCULATION_RUN_OUT_OF_DATE = "calculation_run_out_of_date"
    PROVISIONAL_METRICS = "provisional_metrics"
    NO_PRICE = "no_price"
    NO_VALUATION_RUN = "no_valuation_run"
    VALUATION_RUN_OUT_OF_DATE = "valuation_run_out_of_date"
    NO_VALUATION_MODEL_RUN = "no_valuation_model_run"
    VALUATION_MODEL_RUN_OUT_OF_DATE = "valuation_model_run_out_of_date"
    DIVIDEND_YEARS_UNMATCHED = "dividend_years_unmatched"
    DIVIDEND_ISSUES = "dividend_issues"


class BriefCaveat(BaseModel):
    code: CaveatCode
    message: str


class CompanyBriefRead(BaseModel):
    brief_version: str
    generated_at: AwareDatetime
    company: BriefCompany
    statement_scope: StatementScope
    scope_basis: ScopeBasis
    currency: str
    coverage: BriefCoverage
    price: BriefPrice | None
    """The latest final close."""
    statements: list[BriefStatement]
    """Income statement, balance sheet and cash flow, annual then quarterly."""
    metrics: BriefMetrics | None
    """From the latest stored calculation run; null when there is none."""
    valuation: BriefValuation | None
    """From the latest stored valuation run; null when there is none."""
    valuation_history: list[BriefValuationYear]
    """P/E, price to book and dividend yield at the last fiscal year ends, newest first."""
    peers: list[BriefPeer]
    """The other companies of the sector, with their latest valuation runs."""
    valuation_models: BriefValuationModels | None
    """The latest discounted cash flow and dividend discount run; null when there is none."""
    dividend_analysis: DividendAnalysisRead | None
    """Dividends per fiscal year, payout, cover and yield; null without a face value."""
    dividend_source: str
    dividends: list[DividendRead]
    """The most recent third-party dividend events, newest first."""
    caveats: list[BriefCaveat]
    disclaimer: str
