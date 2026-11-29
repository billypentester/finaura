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
third-party input is provisional.
"""

import hashlib
import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Decimal, localcontext
from enum import StrEnum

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

    def canonical(self) -> str:
        """A stable text form: the same assumptions always give the same text."""
        return json.dumps(
            {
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
            },
            sort_keys=True,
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

    @property
    def name(self) -> str:
        return MODEL_NAMES[self.model]

    @property
    def formula(self) -> str:
        return MODEL_FORMULAS[self.model]

    @property
    def provisional(self) -> bool:
        """Computed with at least one third-party figure."""
        return self.status is MetricStatus.COMPUTED and any(i.third_party for i in self.inputs)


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
    """Identifies the exact inputs and assumptions of a model run (with both engine versions)."""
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
