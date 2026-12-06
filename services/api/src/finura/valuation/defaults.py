"""Market-based default assumptions for the valuation models (owner decision, 2026-11-30).

The owner chose these over entering assumptions company by company; any company
can still be run with its own. Cost of equity is the 10-year PIB yield plus an
equity risk premium (beta 1 for every company); bear and bull move it by two
points and growth by four. The dividend discount model uses each company's own
average payout over its last matched fiscal years.

The rates are dated. When they move, or the payout rule changes, update them
and ``DEFAULTS_VERSION``. A run records the version its rates and payout came
from (``attribute``), so runs made with older defaults show as out of date and
keep what they used. Runs made before that was recorded name the version only
in their note (``noted_defaults_version``).
"""

import re
from dataclasses import dataclass, replace
from decimal import Decimal

from finura.core.errors import DomainValidationError
from finura.dividends.analysis import DividendAnalysis
from finura.valuation.intrinsic import (
    Assumptions,
    PayoutDividend,
    PayoutMethod,
    PayoutProvenance,
    PayoutYear,
    Scenario,
)
from finura.valuation.schemas import (
    PayoutProvenanceRead,
    ScenarioAssumptionsInput,
    ScenariosInput,
    ValuationModelDefaultsRead,
)

DEFAULTS_VERSION = "market-2026-12-05"
RISK_FREE_RATE = Decimal("0.1285")
RISK_FREE_SOURCE = (
    "10-year fixed-rate PIB cut-off yield 12.85% at the 4 Nov 2026 auction "
    "(investify.pk PIB calculator)"
)
EQUITY_RISK_PREMIUM = Decimal("0.06")
FORECAST_YEARS = 5
PAYOUT_YEARS = 3
MAX_PAYOUT = Decimal(1)
"""A company paying out more than it earns cannot keep doing so for ever."""
PAYOUT_PLACES = Decimal("0.0001")


@dataclass(frozen=True)
class _Case:
    cost_of_equity_shift: Decimal
    growth_rate: Decimal
    terminal_growth_rate: Decimal


CASES = {
    "bear": _Case(Decimal("0.02"), Decimal("0.04"), Decimal("0.04")),
    "base": _Case(Decimal(0), Decimal("0.08"), Decimal("0.05")),
    "bull": _Case(Decimal("-0.02"), Decimal("0.12"), Decimal("0.06")),
}


NOTE_PREFIX = "Market defaults "
_NOTED_VERSION = re.compile(rf"^{re.escape(NOTE_PREFIX)}(\S+):")


def payout_provenance(
    analysis: DividendAnalysis, *, dividend_source: str, distribution_source: str
) -> PayoutProvenance | None:
    """The mean payout of the last ``PAYOUT_YEARS`` fiscal years that have one, capped at 100%,
    with the records it came from; ``None`` when no year has one."""
    years = [y for y in analysis.years if y.payout_ratio is not None][-PAYOUT_YEARS:]
    used: list[PayoutYear] = []
    for y in years:
        # A year has a payout only when its dividends matched and its EPS resolved.
        if y.payout_ratio is None or y.dividend_per_share is None or y.eps is None:
            raise ValueError(f"{y.year.label} has a payout ratio without its inputs")
        used.append(
            PayoutYear(
                fiscal_year=y.year.label,
                period_end=y.year.end,
                payout_ratio=y.payout_ratio,
                dividend_per_share=y.dividend_per_share,
                adjustment_factor=y.adjustment_factor,
                dividends=tuple(
                    PayoutDividend(d.event_id, d.ex_date, d.dividend_per_share) for d in y.dividends
                ),
                distribution_observation_ids=y.distribution_observation_ids,
                eps=y.eps.value,
                eps_fact_ids=y.eps.fact_ids,
                eps_observation_ids=y.eps.observation_ids,
                eps_third_party_sources=y.eps.third_party_sources,
            )
        )
    if not used:
        return None
    mean = sum((y.payout_ratio for y in used), Decimal(0)) / len(used)
    return PayoutProvenance(
        method=PayoutMethod.AVERAGE_OF_MATCHED_YEARS,
        defaults_version=DEFAULTS_VERSION,
        payout_ratio=min(mean, MAX_PAYOUT).quantize(PAYOUT_PLACES),
        capped=mean > MAX_PAYOUT,
        dividend_source=dividend_source,
        distribution_source=distribution_source,
        years=tuple(used),
        scenarios=tuple(Scenario),
    )


def _default_rates(scenario: Scenario) -> tuple[Decimal, Decimal, Decimal]:
    """(Cost of equity, growth, terminal growth) of one case."""
    case = CASES[scenario.value]
    cost = RISK_FREE_RATE + EQUITY_RISK_PREMIUM + case.cost_of_equity_shift
    return cost, case.growth_rate, case.terminal_growth_rate


def attribute(entered: Assumptions, payout: PayoutProvenance | None) -> Assumptions:
    """The assumptions with what in them comes from the market defaults recorded.

    The rates are the defaults' when the forecast years and every case's cost
    of equity, growth and terminal growth are this version's. A case's payout
    is the worked-out one (``payout``, the company's current) when it is equal
    to it; the others are the owner's own. Worked out here rather than taken
    from the request, so a hand-typed copy of the defaults is recorded alike.
    """
    rates = entered.forecast_years == FORECAST_YEARS and all(
        (a.cost_of_equity, a.growth_rate, a.terminal_growth_rate) == _default_rates(scenario)
        for scenario, a in entered.scenarios.items()
    )
    scenarios = tuple(
        s
        for s in Scenario
        if payout is not None
        and s in entered.scenarios
        and entered.scenarios[s].payout_ratio == payout.payout_ratio
    )
    return replace(
        entered,
        defaults_version=DEFAULTS_VERSION if rates else None,
        payout_provenance=replace(payout, scenarios=scenarios) if payout and scenarios else None,
    )


def noted_defaults_version(note: str | None) -> str | None:
    """The defaults version a run's note names (``market_defaults`` writes it first).

    Only for runs made before the version was recorded with the assumptions.
    """
    found = _NOTED_VERSION.match(note or "")
    return found.group(1) if found else None


def market_defaults(payout: PayoutProvenance | None) -> ValuationModelDefaultsRead:
    """The default assumptions for one company, with a note saying where they come from.

    ``payout`` is the company's (``payout_provenance``); without one there are no defaults.
    """
    if payout is None:
        raise DomainValidationError(
            "no fiscal year's payout ratio could be worked out (dividends matched to the "
            "year and its EPS); enter the assumptions on the Valuation tab instead"
        )
    payout_years = [y.fiscal_year for y in payout.years]
    base_cost = RISK_FREE_RATE + EQUITY_RISK_PREMIUM
    scenarios = {
        name: ScenarioAssumptionsInput(
            cost_of_equity=base_cost + case.cost_of_equity_shift,
            growth_rate=case.growth_rate,
            terminal_growth_rate=case.terminal_growth_rate,
            payout_ratio=payout.payout_ratio,
        )
        for name, case in CASES.items()
    }
    note = (
        f"{NOTE_PREFIX}{DEFAULTS_VERSION}: cost of equity {base_cost:.2%} = {RISK_FREE_SOURCE} "
        f"+ {EQUITY_RISK_PREMIUM:.0%} equity risk premium (bear +2, bull -2 points); growth 8% "
        f"(bear 4%, bull 12%) for {FORECAST_YEARS} years, then 5% (4%, 6%); payout "
        f"{payout.payout_ratio:.2%}, "
        f"the average of {', '.join(payout_years)}."
    )
    return ValuationModelDefaultsRead(
        forecast_years=FORECAST_YEARS,
        scenarios=ScenariosInput(**scenarios),
        note=note,
        defaults_version=DEFAULTS_VERSION,
        payout_provenance=PayoutProvenanceRead.from_domain(payout),
    )
