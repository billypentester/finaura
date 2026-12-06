"""Deterministic intrinsic-value models: discounted cash flow and dividend discount.

Pure functions over the same inputs as the multiples (verified facts, or
third-party figures standing in for missing ones), one share price, and the
assumptions the owner enters for each run (decision of 2026-11-15: Finura
ships no default rates). Both models are two-stage: the base grows at the
scenario's growth rate for ``forecast_years``, then at the terminal growth
rate for ever (Gordon growth), and everything is discounted at the cost of
equity. Year 1 is one year after the price date; there is no mid-year
convention.

- Discounted cash flow (equity): the base is the last fiscal year's free
  cash flow (operating cash flow + capital expenditure, as the metric engine
  defines it; Pakistani statements report operating cash flow after interest
  and tax paid), and the value per share is the present value / shares in issue.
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
from collections.abc import Callable, Mapping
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
from finura.valuation.engine import (
    VALUATION_VERSION,
    PriceInput,
    last_fiscal_year_inputs,
    latest_trailing_eps,
    shares_in_issue,
)

MODEL_VERSION = "model-0.1.0"
"""Bump whenever a formula or rule changes, so stored results stay attributable."""

PLACES = Decimal("1e-10")
FREE_CASH_FLOW = ((1, "net_cash_from_operating_activities"), (1, "capital_expenditure"))
"""Capital expenditure is printed negative, so it is added (as in the metric engine)."""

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
MODEL_FORMULAS = {
    Model.DCF: (
        "sum(FCF x (1 + g)^t / (1 + r)^t, t = 1..N) + FCF x (1 + g)^N x (1 + g_T) / "
        "(r - g_T) / (1 + r)^N, per share; FCF = last fiscal year's operating cash flow "
        "+ capital expenditure"
    ),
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

    def canonical(self) -> str:
        """A stable text form: the same assumptions always give the same text.

        The defaults version and payout provenance are left out when absent, so
        the owner's own assumptions give the text they gave before both existed.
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

    @property
    def name(self) -> str:
        return MODEL_NAMES[self.model]

    @property
    def formula(self) -> str:
        return MODEL_FORMULAS[self.model]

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


def _dcf_base(facts: FactSet, price: PriceInput, face_value: Decimal | None) -> _Base:
    shares, capital = shares_in_issue(facts, price.trade_date, face_value)
    year, parts = last_fiscal_year_inputs(
        facts, tuple(c for _, c in FREE_CASH_FLOW), price.trade_date
    )
    amount = sum(
        (sign * p.value for (sign, _), p in zip(FREE_CASH_FLOW, parts, strict=True)), Decimal(0)
    )
    if amount <= 0:
        raise UnresolvedInput(
            "negative_base",
            f"free cash flow for the fiscal year to {year[2].isoformat()} is {amount:,}; "
            "a discounted cash flow from a zero or negative base is not meaningful",
        )
    return _Base(amount, shares, (*parts, capital))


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


def _sensitivity(model: Model, base: _Base, years: int, a: ScenarioAssumptions) -> Sensitivity:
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
    return Sensitivity(model, rates, growths, rows)


def _ordered(assumptions: Assumptions) -> list[Scenario]:
    """Bear, base, bull: the scenarios entered, in that order."""
    return [s for s in Scenario if s in assumptions.scenarios]


def value_models(
    facts: FactSet,
    *,
    price: PriceInput,
    face_value: Decimal | None,
    fiscal_year_end_month: int,
    assumptions: Assumptions,
) -> ModelValuation:
    """Both models in every scenario, and a sensitivity table around the base case."""
    if Scenario.BASE not in assumptions.scenarios:
        raise ValueError("the base scenario is required")
    builders: dict[Model, Callable[[], _Base]] = {
        Model.DCF: lambda: _dcf_base(facts, price, face_value),
        Model.DDM: lambda: _ddm_base(facts, price, fiscal_year_end_month),
    }
    results: list[ModelResult] = []
    sensitivities: list[Sensitivity] = []
    for model, build in builders.items():
        try:
            base = build()
        except UnresolvedInput as exc:
            results += [
                ModelResult(
                    model, scenario, MetricStatus.BLOCKED, reason_code=exc.code, reason=exc.message
                )
                for scenario in _ordered(assumptions)
            ]
            continue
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
                    third_party_payout=model is Model.DDM
                    and assumptions.third_party_payout(scenario),
                )
            )
        sensitivities.append(
            _sensitivity(
                model, base, assumptions.forecast_years, assumptions.scenarios[Scenario.BASE]
            )
        )
    return ModelValuation(tuple(results), tuple(sensitivities))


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


def period_of(inputs: tuple[InputUsed, ...]) -> PeriodKey | None:
    """The period of a model's flow input (free cash flow or EPS), for display."""
    flows = [i.period for i in inputs if i.period[0] is not PeriodType.INSTANT]
    return flows[0] if flows else None
