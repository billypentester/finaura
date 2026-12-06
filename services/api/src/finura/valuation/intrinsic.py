"""Deterministic intrinsic-value models: discounted cash flow and dividend discount.

Pure functions over the same inputs as the multiples (verified facts, or
third-party figures standing in for missing ones), one share price, and the
assumptions the owner enters for each run (decision of 2026-11-15: Finura
ships no default rates). Both models are two-stage: the base grows at the
scenario's growth rate for ``forecast_years``, then at the terminal growth
rate for ever (Gordon growth), and everything is discounted at the cost of
equity. Year 1 is one year after the price date; there is no mid-year
convention.

- Discounted cash flow (equity): the base is free cash flow (operating cash
  flow + capital expenditure, as the metric engine defines it; Pakistani
  statements report operating cash flow after interest and tax paid), and the
  value per share is the present value / shares in issue. It is valued on each
  of the free cash flow bases in ``fcf`` (since dcf-base-0.1.0); the primary
  one, the last fiscal year's, is the model's value and the others are
  alternatives shown for comparison.
- Dividend discount: the base is trailing-twelve-month EPS x the payout
  ratio, so next year's dividend is EPS x payout x (1 + growth).

A model whose inputs are missing or not meaningful (a zero or negative base)
is blocked with the reason, for every scenario. A value that uses any
third-party input is provisional; for the dividend discount that includes a
payout ratio worked out from third-party dividends (``PayoutProvenance``).
"""

import hashlib
import json
import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal, localcontext
from enum import StrEnum
from typing import Any

from finura.calculations.engine import (
    FactSet,
    InputUsed,
    MetricStatus,
    PeriodKey,
    UnresolvedInput,
    input_fingerprint,
)
from finura.financials.enums import PeriodType
from finura.valuation import fcf
from finura.valuation.engine import (
    VALUATION_VERSION,
    PriceInput,
    latest_trailing_eps,
    shares_in_issue,
)

MODEL_VERSION = "model-0.1.0"
"""Bump whenever a formula or rule changes, so stored results stay attributable."""

PLACES = Decimal("1e-10")

SENSITIVITY_STEPS = 2
"""Cells either side of the base case in each direction of a sensitivity table."""
COST_OF_EQUITY_STEP = Decimal("0.01")
TERMINAL_GROWTH_STEP = Decimal("0.005")


class Model(StrEnum):
    DCF = "dcf"
    DDM = "ddm"


class Scenario(StrEnum):
    BEAR = "bear"
    BASE = "base"
    BULL = "bull"


MODEL_NAMES = {
    Model.DCF: "Discounted cash flow (equity)",
    Model.DDM: "Dividend discount",
}
DCF_FORMULA = (
    "sum(FCF x (1 + g)^t / (1 + r)^t, t = 1..N) + FCF x (1 + g)^N x (1 + g_T) / "
    "(r - g_T) / (1 + r)^N, per share; FCF = "
)
MODEL_FORMULAS = {
    Model.DCF: DCF_FORMULA + "last fiscal year's operating cash flow + capital expenditure",
    Model.DDM: (
        "sum(D x (1 + g)^t / (1 + r)^t, t = 1..N) + D x (1 + g)^N x (1 + g_T) / "
        "(r - g_T) / (1 + r)^N; D = trailing-twelve-month EPS x payout"
    ),
}


class PayoutMethod(StrEnum):
    ENTERED = "entered"
    """The owner's own payout ratio."""
    AVERAGE_OF_MATCHED_YEARS = "average_of_matched_years"
    """The market defaults' payout: the mean of the company's last matched fiscal years."""


@dataclass(frozen=True)
class PayoutDividend:
    """One dividend record a payout year was matched with."""

    event_id: uuid.UUID
    ex_date: date
    dividend_per_share: Decimal


@dataclass(frozen=True)
class PayoutYear:
    """One fiscal year in a worked-out payout: its dividends over its EPS, both restated."""

    fiscal_year: str
    period_end: date
    payout_ratio: Decimal
    dividend_per_share: Decimal
    """As declared, on the share count of the time."""
    adjustment_factor: Decimal
    """Bonus issues since: dividends are divided by this before the ratio."""
    dividends: tuple[PayoutDividend, ...]
    distribution_observation_ids: tuple[uuid.UUID, ...]
    """The source's total for the year that the dividends add up to."""
    eps: Decimal
    eps_fact_ids: tuple[uuid.UUID, ...]
    eps_observation_ids: tuple[uuid.UUID, ...]
    eps_third_party_sources: tuple[str, ...]
    """Empty when the EPS is a verified fact."""


@dataclass(frozen=True)
class PayoutProvenance:
    """Where a worked-out payout ratio came from (the owner's own payout has none)."""

    method: PayoutMethod
    defaults_version: str
    """The defaults whose payout rule (years, cap) worked it out."""
    payout_ratio: Decimal
    capped: bool
    """The mean was above the cap and the cap is used."""
    dividend_source: str
    distribution_source: str
    years: tuple[PayoutYear, ...]
    scenarios: tuple[Scenario, ...]
    """The cases whose payout ratio this is; any other case's is the owner's own."""

    @property
    def third_party_sources(self) -> tuple[str, ...]:
        eps = {s for y in self.years for s in y.eps_third_party_sources}
        # Dividend records and distributions only come from third parties.
        return tuple(sorted({self.dividend_source, self.distribution_source, *eps}))

    @property
    def third_party(self) -> bool:
        return bool(self.third_party_sources)

    def canonical(self) -> dict[str, Any]:
        """What the value depends on, as plain data; record order does not matter."""
        return {
            "method": self.method.value,
            "defaults_version": self.defaults_version,
            "payout_ratio": str(self.payout_ratio.normalize()),
            "capped": self.capped,
            "dividend_source": self.dividend_source,
            "distribution_source": self.distribution_source,
            "scenarios": sorted(s.value for s in self.scenarios),
            "years": sorted(
                (
                    {
                        "fiscal_year": y.fiscal_year,
                        "period_end": y.period_end.isoformat(),
                        "payout_ratio": str(y.payout_ratio.normalize()),
                        "dividend_per_share": str(y.dividend_per_share.normalize()),
                        "adjustment_factor": str(y.adjustment_factor.normalize()),
                        "dividends": sorted(
                            f"{d.event_id}|{d.ex_date.isoformat()}|"
                            f"{d.dividend_per_share.normalize()}"
                            for d in y.dividends
                        ),
                        "distribution_observation_ids": sorted(
                            str(i) for i in y.distribution_observation_ids
                        ),
                        "eps": str(y.eps.normalize()),
                        "eps_fact_ids": sorted(str(i) for i in y.eps_fact_ids),
                        "eps_observation_ids": sorted(str(i) for i in y.eps_observation_ids),
                        "eps_third_party_sources": sorted(y.eps_third_party_sources),
                    }
                    for y in self.years
                ),
                key=lambda y: str(y["period_end"]),
            ),
        }


@dataclass(frozen=True)
class ScenarioAssumptions:
    """Rates as fractions: 0.18 is 18%."""

    cost_of_equity: Decimal
    growth_rate: Decimal
    """Yearly growth of the base over the forecast years."""
    terminal_growth_rate: Decimal
    """Yearly growth after the forecast years; below the cost of equity."""
    payout_ratio: Decimal
    """Share of EPS paid as dividends (dividend discount only)."""


@dataclass(frozen=True)
class Assumptions:
    forecast_years: int
    scenarios: Mapping[Scenario, ScenarioAssumptions]
    """Always has the base case; bear and bull are optional."""
    defaults_version: str | None = None
    """The market defaults the rates are; ``None`` when they are the owner's own."""
    payout_provenance: PayoutProvenance | None = None
    """Where a worked-out payout came from; ``None`` when every payout is the owner's own."""
    dcf_base: fcf.BasePolicy | None = None
    """The free cash flow bases' policy and checks; ``None`` for a run made before them."""

    def canonical(self) -> str:
        """A stable text form: the same assumptions always give the same text.

        The defaults version, payout provenance and free cash flow base policy are
        left out when absent, so a run made before them keeps its fingerprint.
        """
        payload: dict[str, Any] = {
            "forecast_years": self.forecast_years,
            "scenarios": {
                scenario.value: {
                    # normalize(): 0.18 and 0.180 are the same assumption
                    "cost_of_equity": str(a.cost_of_equity.normalize()),
                    "growth_rate": str(a.growth_rate.normalize()),
                    "terminal_growth_rate": str(a.terminal_growth_rate.normalize()),
                    "payout_ratio": str(a.payout_ratio.normalize()),
                }
                for scenario, a in sorted(self.scenarios.items())
            },
        }
        if self.defaults_version is not None:
            payload["defaults_version"] = self.defaults_version
        if self.payout_provenance is not None:
            payload["payout_provenance"] = self.payout_provenance.canonical()
        if self.dcf_base is not None:
            payload["dcf_base"] = self.dcf_base.canonical()
        return json.dumps(payload, sort_keys=True)

    def third_party_payout(self, scenario: Scenario) -> bool:
        """The scenario's payout was worked out from third-party figures."""
        provenance = self.payout_provenance
        return (
            provenance is not None and scenario in provenance.scenarios and provenance.third_party
        )


@dataclass(frozen=True)
class Breakdown:
    base: Decimal
    """The year-0 amount that grows: free cash flow, or EPS x payout per share."""
    present_value_forecast: Decimal
    present_value_terminal: Decimal
    equity_value: Decimal | None
    """Discounted cash flow only: the value of all shares."""


@dataclass(frozen=True)
class ModelResult:
    model: Model
    scenario: Scenario
    status: MetricStatus
    value_per_share: Decimal | None = None
    difference_to_price: Decimal | None = None
    """Value per share / price - 1: positive when the value is above the price."""
    breakdown: Breakdown | None = None
    reason_code: str | None = None
    reason: str | None = None
    inputs: tuple[InputUsed, ...] = ()
    third_party_payout: bool = False
    """Dividend discount only: the payout ratio was worked out from third-party figures."""
    fcf_base: fcf.FcfBase | None = None
    """Discounted cash flow only: the free cash flow base valued, computed or blocked."""

    @property
    def name(self) -> str:
        return MODEL_NAMES[self.model]

    @property
    def formula(self) -> str:
        base = self.fcf_base
        if base is None or base.method is fcf.BaseMethod.LAST_FISCAL_YEAR:
            return MODEL_FORMULAS[self.model]
        return DCF_FORMULA + base.formula

    @property
    def primary(self) -> bool:
        """The model's value; ``False`` for an alternative free cash flow base."""
        return self.fcf_base is None or self.fcf_base.primary

    @property
    def period(self) -> PeriodKey | None:
        """The period of the base grown: the free cash flow base's, else the flow input's."""
        if self.fcf_base is not None:
            return self.fcf_base.period
        return period_of(self.inputs)

    @property
    def provisional(self) -> bool:
        """Computed with at least one third-party figure, the payout ratio included."""
        return self.status is MetricStatus.COMPUTED and (
            self.third_party_payout or any(i.third_party for i in self.inputs)
        )


@dataclass(frozen=True)
class Sensitivity:
    """Base-case value per share for costs of equity (rows) x terminal growth (columns)."""

    model: Model
    cost_of_equity: tuple[Decimal, ...]
    terminal_growth_rate: tuple[Decimal, ...]
    values: tuple[tuple[Decimal | None, ...], ...]
    """``None`` where the cost of equity is not above the terminal growth rate."""
    base_method: fcf.BaseMethod | None = None
    """Discounted cash flow only: the free cash flow base the table is for."""


@dataclass(frozen=True)
class ModelValuation:
    results: tuple[ModelResult, ...]
    sensitivities: tuple[Sensitivity, ...]


@dataclass(frozen=True)
class _Base:
    """What one model grows and discounts, before any assumption is applied."""

    amount: Decimal
    """Free cash flow (all shares) or EPS (per share)."""
    per_share_divisor: Decimal
    """Shares in issue for the discounted cash flow; 1 for the dividend discount."""
    inputs: tuple[InputUsed, ...]


def _divide(numerator: Decimal, denominator: Decimal) -> Decimal:
    with localcontext() as context:
        context.prec = 34
        return numerator / denominator


def _quantize(value: Decimal) -> Decimal:
    return value.quantize(PLACES, rounding=ROUND_HALF_EVEN)


def present_values(
    base: Decimal,
    *,
    years: int,
    cost_of_equity: Decimal,
    growth_rate: Decimal,
    terminal_growth_rate: Decimal,
) -> tuple[Decimal, Decimal]:
    """(Present value of the forecast years, present value of the terminal value)."""
    if cost_of_equity <= terminal_growth_rate:
        raise ValueError("the cost of equity must be above the terminal growth rate")
    with localcontext() as context:
        context.prec = 34
        forecast = Decimal(0)
        amount = base
        discount = Decimal(1)
        for _ in range(years):
            amount *= 1 + growth_rate
            discount *= 1 + cost_of_equity
            forecast += amount / discount
        terminal = amount * (1 + terminal_growth_rate) / (cost_of_equity - terminal_growth_rate)
        return forecast, terminal / discount


def _ddm_base(facts: FactSet, price: PriceInput, year_end_month: int) -> _Base:
    eps = latest_trailing_eps(facts, price.trade_date, year_end_month)
    if eps.value <= 0:
        raise UnresolvedInput(
            "negative_base",
            f"trailing-twelve-month EPS is {eps.value}; a dividend discount from zero or "
            "negative earnings is not meaningful",
        )
    return _Base(eps.value, Decimal(1), (eps,))


def _value(
    model: Model, base: _Base, years: int, a: ScenarioAssumptions
) -> tuple[Decimal, Breakdown]:
    grown = base.amount * a.payout_ratio if model is Model.DDM else base.amount
    forecast, terminal = present_values(
        grown,
        years=years,
        cost_of_equity=a.cost_of_equity,
        growth_rate=a.growth_rate,
        terminal_growth_rate=a.terminal_growth_rate,
    )
    total = forecast + terminal
    breakdown = Breakdown(
        base=_quantize(grown),
        present_value_forecast=_quantize(forecast),
        present_value_terminal=_quantize(terminal),
        equity_value=_quantize(total) if model is Model.DCF else None,
    )
    return _quantize(_divide(total, base.per_share_divisor)), breakdown


def _sensitivity(
    model: Model,
    base: _Base,
    years: int,
    a: ScenarioAssumptions,
    base_method: fcf.BaseMethod | None = None,
) -> Sensitivity:
    offsets = range(-SENSITIVITY_STEPS, SENSITIVITY_STEPS + 1)
    rates = tuple(a.cost_of_equity + n * COST_OF_EQUITY_STEP for n in offsets)
    growths = tuple(a.terminal_growth_rate + n * TERMINAL_GROWTH_STEP for n in offsets)
    rows = tuple(
        tuple(
            _value(
                model,
                base,
                years,
                ScenarioAssumptions(rate, a.growth_rate, growth, a.payout_ratio),
            )[0]
            if rate > 0 and rate > growth
            else None
            for growth in growths
        )
        for rate in rates
    )
    return Sensitivity(model, rates, growths, rows, base_method)


def _ordered(assumptions: Assumptions) -> list[Scenario]:
    """Bear, base, bull: the scenarios entered, in that order."""
    return [s for s in Scenario if s in assumptions.scenarios]


def _blocked(
    model: Model,
    assumptions: Assumptions,
    code: str | None,
    reason: str | None,
    fcf_base: fcf.FcfBase | None = None,
) -> list[ModelResult]:
    return [
        ModelResult(
            model,
            scenario,
            MetricStatus.BLOCKED,
            reason_code=code,
            reason=reason,
            fcf_base=fcf_base,
        )
        for scenario in _ordered(assumptions)
    ]


def _valued(
    model: Model,
    base: _Base,
    price: PriceInput,
    assumptions: Assumptions,
    fcf_base: fcf.FcfBase | None = None,
) -> tuple[list[ModelResult], Sensitivity]:
    """Every case of one model on one base, and the base case's sensitivity table."""
    results: list[ModelResult] = []
    for scenario in _ordered(assumptions):
        per_share, breakdown = _value(
            model, base, assumptions.forecast_years, assumptions.scenarios[scenario]
        )
        results.append(
            ModelResult(
                model,
                scenario,
                MetricStatus.COMPUTED,
                value_per_share=per_share,
                difference_to_price=_quantize(_divide(per_share, price.price) - 1),
                breakdown=breakdown,
                inputs=base.inputs,
                third_party_payout=model is Model.DDM and assumptions.third_party_payout(scenario),
                fcf_base=fcf_base,
            )
        )
    table = _sensitivity(
        model,
        base,
        assumptions.forecast_years,
        assumptions.scenarios[Scenario.BASE],
        fcf_base.method if fcf_base else None,
    )
    return results, table


def _dcf(
    facts: FactSet,
    price: PriceInput,
    face_value: Decimal | None,
    fiscal_year_end_month: int,
    assumptions: Assumptions,
) -> list[tuple[list[ModelResult], Sensitivity | None]]:
    """The discounted cash flow on every free cash flow base, in ``fcf.BaseMethod`` order."""
    analysis = fcf.analyse(
        facts,
        on_or_before=price.trade_date,
        year_end_month=fiscal_year_end_month,
        policy=assumptions.dcf_base or fcf.CURRENT_POLICY,
    )
    try:
        shares, capital = shares_in_issue(facts, price.trade_date, face_value)
    except UnresolvedInput as exc:
        return [
            (_blocked(Model.DCF, assumptions, exc.code, exc.message, fcf_base=b), None)
            for b in analysis.bases
        ]
    found: list[tuple[list[ModelResult], Sensitivity | None]] = []
    for b in analysis.bases:
        if b.status is not MetricStatus.COMPUTED or b.amount is None:
            found.append(
                (_blocked(Model.DCF, assumptions, b.reason_code, b.reason, fcf_base=b), None)
            )
            continue
        base = _Base(b.amount, shares, (*b.inputs, capital))
        found.append(_valued(Model.DCF, base, price, assumptions, b))
    return found


def value_models(
    facts: FactSet,
    *,
    price: PriceInput,
    face_value: Decimal | None,
    fiscal_year_end_month: int,
    assumptions: Assumptions,
) -> ModelValuation:
    """Both models in every scenario, with a sensitivity table around each base case.

    The discounted cash flow is valued on every free cash flow base; the results
    are the primary base's cases, the dividend discount's, then the alternatives'.
    """
    if Scenario.BASE not in assumptions.scenarios:
        raise ValueError("the base scenario is required")
    dcf = _dcf(facts, price, face_value, fiscal_year_end_month, assumptions)
    ddm: tuple[list[ModelResult], Sensitivity | None]
    try:
        ddm = _valued(Model.DDM, _ddm_base(facts, price, fiscal_year_end_month), price, assumptions)
    except UnresolvedInput as exc:
        ddm = (_blocked(Model.DDM, assumptions, exc.code, exc.message), None)
    primary = [found for found in dcf if found[0][0].primary]
    ordered = [*primary, ddm, *(found for found in dcf if not found[0][0].primary)]
    return ModelValuation(
        tuple(r for results, _ in ordered for r in results),
        tuple(table for _, table in ordered if table is not None),
    )


def model_fingerprint(
    facts: FactSet,
    *,
    price: PriceInput,
    face_value: Decimal | None,
    assumptions: Assumptions,
) -> str:
    """Identifies the exact inputs and assumptions of a model run (with both engine versions).

    The assumptions' canonical text carries the defaults version and the payout's
    dividend records when the run used them; the note and who ran it are left out.
    """
    rows = [
        MODEL_VERSION,
        VALUATION_VERSION,  # trailing EPS and shares in issue come from that engine
        input_fingerprint(facts),
        f"price|{price.price_id}|{price.trade_date}|{price.price}|{price.currency}",
        f"face_value|{face_value}",
        f"assumptions|{assumptions.canonical()}",
    ]
    return hashlib.sha256("\n".join(rows).encode()).hexdigest()


def _input_rows(inputs: Iterable[InputUsed]) -> list[str]:
    return [
        f"input|{i.concept}|{i.value}|{i.period[0].value}|{i.period[1]}|{i.period[2]}|"
        f"{','.join(sorted(map(str, i.fact_ids)))}|{','.join(sorted(map(str, i.observation_ids)))}|"
        f"{','.join(i.third_party_sources)}|{i.derived_from}"
        for i in inputs
    ]


def model_fingerprints(
    valuation: ModelValuation,
    *,
    price: PriceInput,
    face_value: Decimal | None,
    assumptions: Assumptions,
) -> dict[Model, str]:
    """Per model, what its values depend on, so a change to one leaves the other current.

    Each holds both engine versions, the price, the face value, the forecast years
    and every case's rates, and its own results' inputs, statuses and reasons. The
    discounted cash flow adds its base policy and each base's periods, flags and
    boundaries; the dividend discount adds every case's payout and where it came from.
    """
    shared = [
        MODEL_VERSION,
        VALUATION_VERSION,
        f"price|{price.price_id}|{price.trade_date}|{price.price}|{price.currency}",
        f"face_value|{face_value}",
        f"forecast_years|{assumptions.forecast_years}",
        f"defaults_version|{assumptions.defaults_version}",
        *(
            f"rates|{s.value}|{a.cost_of_equity.normalize()}|{a.growth_rate.normalize()}|"
            f"{a.terminal_growth_rate.normalize()}"
            for s, a in sorted(assumptions.scenarios.items())
        ),
    ]
    own: dict[Model, list[str]] = {
        Model.DCF: [
            "dcf_base|"
            + json.dumps(assumptions.dcf_base.canonical() if assumptions.dcf_base else None)
        ],
        Model.DDM: [
            *(
                f"payout|{s.value}|{a.payout_ratio.normalize()}"
                for s, a in sorted(assumptions.scenarios.items())
            ),
            "payout_provenance|"
            + json.dumps(
                assumptions.payout_provenance.canonical()
                if assumptions.payout_provenance
                else None,
                sort_keys=True,
            ),
        ],
    }
    for result in valuation.results:
        rows = own[result.model]
        rows.append(
            f"result|{result.scenario.value}|{result.status.value}|{result.reason_code}|"
            f"{result.reason}"
        )
        rows += _input_rows(result.inputs)
        if result.fcf_base is not None:
            rows.append("fcf_base|" + json.dumps(result.fcf_base.canonical(), sort_keys=True))
    return {
        model: hashlib.sha256("\n".join([*shared, *own[model]]).encode()).hexdigest()
        for model in Model
    }


def period_of(inputs: tuple[InputUsed, ...]) -> PeriodKey | None:
    """The period of a model's flow input (free cash flow or EPS), for display."""
    flows = [i.period for i in inputs if i.period[0] is not PeriodType.INSTANT]
    return flows[0] if flows else None
