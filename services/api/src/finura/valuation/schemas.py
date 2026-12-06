import uuid
from dataclasses import replace
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from finura.calculations.definitions import MetricUnit
from finura.calculations.engine import MetricStatus
from finura.core.types import FinancialDecimal
from finura.financials.enums import PeriodType, StatementScope
from finura.valuation import fcf
from finura.valuation.intrinsic import (
    Assumptions,
    Model,
    PayoutDividend,
    PayoutMethod,
    PayoutProvenance,
    PayoutYear,
    Scenario,
    ScenarioAssumptions,
)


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
    """One run's assumptions: the owner's own, or the market defaults (defaults.py)."""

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


class PayoutDividendRead(BaseModel):
    event_id: uuid.UUID
    ex_date: date
    dividend_per_share: Decimal


class PayoutYearRead(BaseModel):
    fiscal_year: str
    period_end: date
    payout_ratio: Decimal
    dividend_per_share: Decimal
    """As declared, on the share count of the time."""
    adjustment_factor: Decimal
    """Bonus issues since: the dividend is divided by this before the ratio."""
    dividends: list[PayoutDividendRead]
    distribution_observation_ids: list[uuid.UUID]
    eps: Decimal
    eps_fact_ids: list[uuid.UUID]
    eps_observation_ids: list[uuid.UUID]
    eps_third_party_sources: list[str]
    """Empty when the EPS is a verified fact."""

    @classmethod
    def from_domain(cls, year: PayoutYear) -> "PayoutYearRead":
        return cls(
            fiscal_year=year.fiscal_year,
            period_end=year.period_end,
            payout_ratio=year.payout_ratio,
            dividend_per_share=year.dividend_per_share,
            adjustment_factor=year.adjustment_factor,
            dividends=[
                PayoutDividendRead(
                    event_id=d.event_id, ex_date=d.ex_date, dividend_per_share=d.dividend_per_share
                )
                for d in year.dividends
            ],
            distribution_observation_ids=list(year.distribution_observation_ids),
            eps=year.eps,
            eps_fact_ids=list(year.eps_fact_ids),
            eps_observation_ids=list(year.eps_observation_ids),
            eps_third_party_sources=list(year.eps_third_party_sources),
        )

    def to_domain(self) -> PayoutYear:
        return PayoutYear(
            fiscal_year=self.fiscal_year,
            period_end=self.period_end,
            payout_ratio=self.payout_ratio,
            dividend_per_share=self.dividend_per_share,
            adjustment_factor=self.adjustment_factor,
            dividends=tuple(
                PayoutDividend(d.event_id, d.ex_date, d.dividend_per_share) for d in self.dividends
            ),
            distribution_observation_ids=tuple(self.distribution_observation_ids),
            eps=self.eps,
            eps_fact_ids=tuple(self.eps_fact_ids),
            eps_observation_ids=tuple(self.eps_observation_ids),
            eps_third_party_sources=tuple(self.eps_third_party_sources),
        )


class PayoutProvenanceRead(BaseModel):
    """A payout ratio worked out from the company's dividends and EPS (the market defaults')."""

    method: Literal[PayoutMethod.AVERAGE_OF_MATCHED_YEARS]
    defaults_version: str
    """The defaults whose payout rule (years averaged, cap) worked it out."""
    payout_ratio: Decimal
    capped: bool
    """The average was above 100% and 100% is used."""
    dividend_source: str
    distribution_source: str
    """The source of each year's declared total the dividends were matched to."""
    years: list[PayoutYearRead]
    scenarios: list[Scenario]
    """The cases whose payout ratio this is; any other case's is the owner's own."""
    third_party: bool
    """Worked out from third-party figures: the dividend discount values using it are
    provisional. Dividend records and distributions always are."""
    third_party_sources: list[str]

    @classmethod
    def from_domain(cls, provenance: PayoutProvenance) -> "PayoutProvenanceRead":
        return cls(
            method=PayoutMethod.AVERAGE_OF_MATCHED_YEARS,
            defaults_version=provenance.defaults_version,
            payout_ratio=provenance.payout_ratio,
            capped=provenance.capped,
            dividend_source=provenance.dividend_source,
            distribution_source=provenance.distribution_source,
            years=[PayoutYearRead.from_domain(y) for y in provenance.years],
            scenarios=list(provenance.scenarios),
            third_party=provenance.third_party,
            third_party_sources=list(provenance.third_party_sources),
        )

    def to_domain(self) -> PayoutProvenance:
        """``third_party`` and its sources follow from the years; they are not read back."""
        return PayoutProvenance(
            method=self.method,
            defaults_version=self.defaults_version,
            payout_ratio=self.payout_ratio,
            capped=self.capped,
            dividend_source=self.dividend_source,
            distribution_source=self.distribution_source,
            years=tuple(y.to_domain() for y in self.years),
            scenarios=tuple(self.scenarios),
        )


class EnteredPayoutRead(BaseModel):
    """Every case's payout ratio is the owner's own."""

    method: Literal[PayoutMethod.ENTERED]


PayoutSource = Annotated[EnteredPayoutRead | PayoutProvenanceRead, Field(discriminator="method")]


class DcfBasePolicyRead(BaseModel):
    """The free cash flow bases' policy and checks a run used, and its primary base."""

    policy_version: str
    checks_version: str
    primary: fcf.BaseMethod

    @classmethod
    def from_domain(cls, policy: fcf.BasePolicy) -> "DcfBasePolicyRead":
        return cls(
            policy_version=policy.policy_version,
            checks_version=policy.checks_version,
            primary=policy.primary,
        )

    def to_domain(self) -> fcf.BasePolicy:
        return fcf.BasePolicy(self.policy_version, self.checks_version, self.primary)


class ModelRunAssumptionsRead(ModelAssumptions):
    """A stored run's assumptions, with what in them came from the market defaults."""

    defaults_version: str | None = None
    """The market defaults the rates are; ``None`` when they are the owner's own, or for a
    run made before this was recorded (its note may name the defaults)."""
    payout_provenance: PayoutSource | None = None
    """Where the payout ratio came from; ``None`` for a run made before this was recorded."""
    dcf_base: DcfBasePolicyRead | None = None
    """The free cash flow bases' policy and checks; ``None`` for a run made before them
    (its discounted cash flow is the last fiscal year's alone)."""

    @classmethod
    def from_domain(cls, assumptions: Assumptions) -> "ModelRunAssumptionsRead":
        entered = {
            scenario: ScenarioAssumptionsInput(
                cost_of_equity=a.cost_of_equity,
                growth_rate=a.growth_rate,
                terminal_growth_rate=a.terminal_growth_rate,
                payout_ratio=a.payout_ratio,
            )
            for scenario, a in assumptions.scenarios.items()
        }
        provenance = assumptions.payout_provenance
        return cls(
            forecast_years=assumptions.forecast_years,
            scenarios=ScenariosInput(
                bear=entered.get(Scenario.BEAR),
                base=entered[Scenario.BASE],
                bull=entered.get(Scenario.BULL),
            ),
            defaults_version=assumptions.defaults_version,
            payout_provenance=PayoutProvenanceRead.from_domain(provenance)
            if provenance
            else EnteredPayoutRead(method=PayoutMethod.ENTERED),
            dcf_base=DcfBasePolicyRead.from_domain(assumptions.dcf_base)
            if assumptions.dcf_base
            else None,
        )

    def to_assumptions(self) -> Assumptions:
        provenance = self.payout_provenance
        return replace(
            super().to_assumptions(),
            defaults_version=self.defaults_version,
            payout_provenance=provenance.to_domain()
            if isinstance(provenance, PayoutProvenanceRead)
            else None,
            dcf_base=self.dcf_base.to_domain() if self.dcf_base else None,
        )


class ValuationModelDefaultsRead(ValuationModelRunCreate):
    """The market defaults for one company: assumptions ready to run or adjust, and what
    they come from. Only the assumptions and the note are read back when run."""

    defaults_version: str
    payout_provenance: PayoutProvenanceRead


class FcfFlagRead(BaseModel):
    """A deterministic check on the cash flow of a year, or of two consecutive years."""

    code: str
    severity: fcf.Severity
    """``blocking``: no average or normalised margin spans it; ``warning``: read before
    relying on a base that includes it."""
    subject: str
    period_end: date
    message: str

    @classmethod
    def from_domain(cls, flag: fcf.Flag) -> "FcfFlagRead":
        return cls(
            code=flag.code,
            severity=flag.severity,
            subject=flag.subject,
            period_end=flag.period_end,
            message=flag.message,
        )


class FcfBoundaryRead(BaseModel):
    """Whether two consecutive fiscal years in a base are comparable."""

    earlier: str
    later: str
    period_end: date
    revenue_change: Decimal | None
    """Later / earlier - 1; ``None`` when not available for both years."""
    total_assets_change: Decimal | None
    outcome: fcf.Comparability
    reason: str

    @classmethod
    def from_domain(cls, found: fcf.Boundary) -> "FcfBoundaryRead":
        return cls(
            earlier=found.earlier,
            later=found.later,
            period_end=found.period_end,
            revenue_change=found.revenue_change,
            total_assets_change=found.total_assets_change,
            outcome=found.outcome,
            reason=found.reason,
        )


class FcfBasePeriodRead(BaseModel):
    """One period a free cash flow base adds up (its inputs' sources are in the result's)."""

    label: str
    period_type: PeriodType
    period_start: date | None
    period_end: date
    weight: Decimal
    """+1 or -1 (trailing twelve months), 1 / years (averages), 1 (last fiscal year)."""
    operating_cash_flow: Decimal
    capital_expenditure: Decimal
    free_cash_flow: Decimal
    revenue: Decimal | None
    """The normalised base only."""
    third_party_sources: list[str]
    """Empty when every figure of the period is a verified fact."""

    @classmethod
    def from_domain(cls, period: fcf.BasePeriod) -> "FcfBasePeriodRead":
        period_type, start, end = period.period
        return cls(
            label=period.label,
            period_type=period_type,
            period_start=start,
            period_end=end,
            weight=period.weight,
            operating_cash_flow=period.operating_cash_flow.value,
            capital_expenditure=period.capital_expenditure.value,
            free_cash_flow=period.free_cash_flow,
            revenue=period.revenue.value if period.revenue else None,
            third_party_sources=sorted({s for i in period.inputs for s in i.third_party_sources}),
        )


class FcfBaseRead(BaseModel):
    """The free cash flow a discounted cash flow grows, worked out one way."""

    method: fcf.BaseMethod
    name: str
    formula: str
    label: str
    """The periods it covers."""
    primary: bool
    selection: str
    """Why it is, or is not, the discounted cash flow's value."""
    status: MetricStatus
    amount: Decimal | None
    """Also given when it is blocked for being zero or negative."""
    reason_code: str | None
    reason: str | None
    periods: list[FcfBasePeriodRead]
    trailing_revenue: Decimal | None
    """The normalised base: the revenue its margin is applied to."""
    normalized_margin: Decimal | None
    flags: list[FcfFlagRead]
    boundaries: list[FcfBoundaryRead]
    provisional: bool
    policy_version: str
    checks_version: str

    @classmethod
    def from_domain(cls, base: fcf.FcfBase, policy: fcf.BasePolicy) -> "FcfBaseRead":
        return cls(
            method=base.method,
            name=base.name,
            formula=base.formula,
            label=base.label,
            primary=base.primary,
            selection=base.selection,
            status=base.status,
            amount=base.amount,
            reason_code=base.reason_code,
            reason=base.reason,
            periods=[FcfBasePeriodRead.from_domain(p) for p in base.periods],
            trailing_revenue=base.trailing_revenue.value if base.trailing_revenue else None,
            normalized_margin=base.normalized_margin,
            flags=[FcfFlagRead.from_domain(f) for f in base.flags],
            boundaries=[FcfBoundaryRead.from_domain(b) for b in base.boundaries],
            provisional=base.provisional,
            policy_version=policy.policy_version,
            checks_version=policy.checks_version,
        )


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
    """The period of the free cash flow or EPS the model grows (for a free cash flow
    average, its first fiscal year's start to its last one's end)."""
    value_per_share: Decimal | None
    difference_to_price: Decimal | None
    """Value per share / price - 1: positive when the value is above the price."""
    breakdown: ModelBreakdownRead | None
    reason_code: str | None
    reason: str | None
    provisional: bool
    inputs: list[dict[str, Any]]
    base_method: fcf.BaseMethod | None = None
    """Discounted cash flow only: the free cash flow base valued (the last fiscal year's
    for a run made before dcf-base-0.1.0)."""
    primary: bool = True
    """The model's value; ``False`` for an alternative free cash flow base, shown for
    comparison only."""
    fcf_base: FcfBaseRead | None = None
    """How the free cash flow base was worked out; ``None`` for a run made before."""
    model_fingerprint: str | None = None
    """What this model's values depend on (``intrinsic.model_fingerprints``); ``None``
    for a run made before dcf-base-0.1.0."""

    @model_validator(mode="after")
    def _dcf_base_before_variants(self) -> "ModelValueRead":
        if self.model is Model.DCF and self.base_method is None:
            self.base_method = fcf.BaseMethod.LAST_FISCAL_YEAR
        return self


class SensitivityRead(BaseModel):
    model: Model
    cost_of_equity: list[Decimal]
    terminal_growth_rate: list[Decimal]
    values: list[list[Decimal | None]]
    """Rows follow ``cost_of_equity``, columns ``terminal_growth_rate``."""
    base_method: fcf.BaseMethod | None = None
    """Discounted cash flow only: the free cash flow base of the table."""

    @model_validator(mode="after")
    def _dcf_base_before_variants(self) -> "SensitivityRead":
        if self.model is Model.DCF and self.base_method is None:
            self.base_method = fcf.BaseMethod.LAST_FISCAL_YEAR
        return self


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
    assumptions: ModelRunAssumptionsRead
    note: str | None
    computed_count: int
    blocked_count: int
    provisional_count: int
    created_by: str
    created_at: AwareDatetime
    results: list[ModelValueRead]
    sensitivities: list[SensitivityRead]


class StaleReason(StrEnum):
    MODEL_VERSION = "model_version"
    NO_PRICE = "no_price"
    INPUTS_CHANGED = "inputs_changed"
    """The price, the face value, or the financial inputs the models use (per model for a
    run made since dcf-base-0.1.0; both models before)."""
    DEFAULTS_VERSION = "defaults_version"
    """The run's rates or payout came from older market defaults."""
    PAYOUT_CHANGED = "payout_changed"
    """The dividends or EPS its worked-out payout came from changed."""
    PAYOUT_NOT_RECORDED = "payout_not_recorded"
    """A run made with the market defaults before their payout's records were kept."""
    DCF_BASES_NOT_RECORDED = "dcf_bases_not_recorded"
    """A run made before the free cash flow bases and checks (dcf-base-0.1.0)."""
    DCF_BASE_POLICY = "dcf_base_policy"
    """The run's free cash flow base policy or checks are not the current ones."""


class ModelStalenessRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    reason: StaleReason
    models: list[Model]
    """The models whose values it affects; the others still hold."""
    message: str


class ValuationModelStatusRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    latest_run: ValuationModelRunRead | None
    latest_is_current: bool
    """The latest run used the current price, inputs, payout, defaults and model version."""
    stale_reasons: list[ModelStalenessRead]
    """Why the latest run is not current, and which models each reason affects."""
    defaults_version: str
    """The current market defaults."""
