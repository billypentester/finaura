"""Market-based default assumptions for the valuation models (owner decision, 2026-11-30).

The owner chose these over entering assumptions company by company; any company
can still be run with its own. Cost of equity is the 10-year PIB yield plus an
equity risk premium (beta 1 for every company); bear and bull move it by two
points and growth by four. The dividend discount model uses each company's own
average payout over its last matched fiscal years.

The rates are dated. When they move, update them and ``DEFAULTS_VERSION``; runs
made with older defaults keep the note saying which ones they used.
"""

from dataclasses import dataclass
from decimal import Decimal

from finura.core.errors import DomainValidationError
from finura.dividends.analysis import DividendAnalysis
from finura.valuation.schemas import (
    ScenarioAssumptionsInput,
    ScenariosInput,
    ValuationModelRunCreate,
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


def average_payout(analysis: DividendAnalysis) -> tuple[Decimal, list[str]]:
    """The mean payout of the last ``PAYOUT_YEARS`` fiscal years that have one, capped at 100%."""
    years = [y for y in analysis.years if y.payout_ratio is not None][-PAYOUT_YEARS:]
    if not years:
        raise DomainValidationError(
            "no fiscal year's payout ratio could be worked out (dividends matched to the "
            "year and its EPS); enter the assumptions on the Valuation tab instead"
        )
    total = sum((y.payout_ratio for y in years if y.payout_ratio is not None), Decimal(0))
    mean = min(total / len(years), MAX_PAYOUT).quantize(PAYOUT_PLACES)
    return mean, [y.year.label for y in years]


def market_defaults(analysis: DividendAnalysis) -> ValuationModelRunCreate:
    """The default assumptions for one company, with a note saying where they come from."""
    payout, payout_years = average_payout(analysis)
    base_cost = RISK_FREE_RATE + EQUITY_RISK_PREMIUM
    scenarios = {
        name: ScenarioAssumptionsInput(
            cost_of_equity=base_cost + case.cost_of_equity_shift,
            growth_rate=case.growth_rate,
            terminal_growth_rate=case.terminal_growth_rate,
            payout_ratio=payout,
        )
        for name, case in CASES.items()
    }
    note = (
        f"Market defaults {DEFAULTS_VERSION}: cost of equity {base_cost:.2%} = {RISK_FREE_SOURCE} "
        f"+ {EQUITY_RISK_PREMIUM:.0%} equity risk premium (bear +2, bull -2 points); growth 8% "
        f"(bear 4%, bull 12%) for {FORECAST_YEARS} years, then 5% (4%, 6%); payout {payout:.2%}, "
        f"the average of {', '.join(payout_years)}."
    )
    return ValuationModelRunCreate(
        forecast_years=FORECAST_YEARS,
        scenarios=ScenariosInput(**scenarios),
        note=note,
    )
