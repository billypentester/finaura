"""Free cash flow bases for the discounted cash flow, and deterministic checks on them.

The discounted cash flow grows one amount of free cash flow (operating cash
flow + capital expenditure, as the metric engine defines it). Since
``dcf-base-0.1.0`` that amount is worked out five ways, each on its own:

- last fiscal year: the latest fiscal year's free cash flow (the only method
  before; unchanged);
- trailing twelve months: the latest year to date + the last fiscal year -
  the same months a year earlier, for operating cash flow and capital
  expenditure alike (as the trailing P/E does for EPS);
- three-year and five-year averages: the mean of the latest three or five
  consecutive fiscal years;
- normalised: the mean free cash flow margin (free cash flow / revenue) of the
  latest five fiscal years x trailing-twelve-month revenue.

A base whose periods are missing is blocked: an older year never stands in.
Averages and the normalised margin are also blocked when a fiscal year in
their window is not a standard fiscal year, or when two consecutive years in
it are not shown to be comparable (``boundary``). A zero or negative base is
blocked as not meaningful, but its amount is kept for comparison.

The checks (``CHECKS_VERSION``, thresholds below) flag unusual years and
possible structural breaks for a person to read. They never correct a figure
and nothing but these rules decides whether two years are comparable.

Which base is the valuation (``PRIMARY``) is fixed by policy, never by which
value is higher or lower: the last fiscal year, as before, until the owner
approves a selection rule. The others are shown for comparison only.
"""

import calendar
import itertools
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal, localcontext
from enum import StrEnum

from finura.calculations.engine import FactSet, InputUsed, MetricStatus, PeriodKey, UnresolvedInput
from finura.financials.enums import PeriodType
from finura.financials.fiscal import fiscal_label
from finura.valuation.engine import (
    combine,
    fiscal_year_start,
    last_fiscal_year_inputs,
    latest_cumulative,
    trailing_parts,
    trailing_period,
)

BASE_POLICY_VERSION = "dcf-base-0.1.0"
"""The bases, how each is worked out and blocked, and which is primary. Bump on any change."""
CHECKS_VERSION = "fcf-checks-0.1.0"
"""The checks and their thresholds below. Bump on any change."""

OPERATING_CASH_FLOW = "net_cash_from_operating_activities"
CAPITAL_EXPENDITURE = "capital_expenditure"
CASH_FLOW = (OPERATING_CASH_FLOW, CAPITAL_EXPENDITURE)
"""Capital expenditure is printed negative, so free cash flow is their sum."""
REVENUE = "revenue"
PROFIT_AFTER_TAX = "profit_after_tax"
TOTAL_ASSETS = "total_assets"

CHECKED_YEARS = 5
"""The checks look at the latest five fiscal years, the longest window a base uses."""
NORMALIZED_YEARS = 5
"""A margin over a full cycle of years, not one or two."""

# Thresholds (CHECKS_VERSION). Ratios are this year's figure over the reference.
UNUSUAL_HIGH = Decimal(2)
UNUSUAL_LOW = Decimal("0.5")
"""A year's free cash flow at 2x or more, or half or less, of the median of the other years."""
UNUSUAL_MIN_OTHER_YEARS = 3
"""Fewer other years than this give no median to compare with."""
CAPEX_INTENSITY_STEP = Decimal(2)
"""Capital expenditure / revenue doubling or halving from the year before ..."""
CAPEX_INTENSITY_MIN_CHANGE = Decimal("0.02")
"""... and moving by at least two percentage points of revenue."""
FCF_TO_PROFIT_LOW = Decimal("0.5")
FCF_TO_PROFIT_HIGH = Decimal(2)
"""Free cash flow below half, or above twice, profit after tax."""
REVENUE_STEP = Decimal("1.5")
"""Revenue up 50% or more, or down to two thirds or less, from the year before."""
TOTAL_ASSETS_STEP = Decimal("1.4")
"""Total assets up 40% or more, or down to 1 / 1.4 (71%) or less, from the year before."""

PLACES = Decimal("1e-10")
MILLION = Decimal(1_000_000)


class BaseMethod(StrEnum):
    LAST_FISCAL_YEAR = "last_fiscal_year"
    TRAILING_TWELVE_MONTHS = "trailing_twelve_months"
    THREE_YEAR_AVERAGE = "three_year_average"
    FIVE_YEAR_AVERAGE = "five_year_average"
    NORMALIZED = "normalized_fcf"


PRIMARY = BaseMethod.LAST_FISCAL_YEAR
"""The base the discounted cash flow's value is (BASE_POLICY_VERSION)."""

BASE_NAMES = {
    BaseMethod.LAST_FISCAL_YEAR: "Last fiscal year",
    BaseMethod.TRAILING_TWELVE_MONTHS: "Trailing twelve months",
    BaseMethod.THREE_YEAR_AVERAGE: "Three-year average",
    BaseMethod.FIVE_YEAR_AVERAGE: "Five-year average",
    BaseMethod.NORMALIZED: "Normalised margin",
}
BASE_FORMULAS = {
    BaseMethod.LAST_FISCAL_YEAR: "operating cash flow + capital expenditure, last fiscal year",
    BaseMethod.TRAILING_TWELVE_MONTHS: (
        "(operating cash flow + capital expenditure): year to date + last fiscal year "
        "- same months a year earlier"
    ),
    BaseMethod.THREE_YEAR_AVERAGE: (
        "mean of (operating cash flow + capital expenditure) over the latest three "
        "consecutive fiscal years"
    ),
    BaseMethod.FIVE_YEAR_AVERAGE: (
        "mean of (operating cash flow + capital expenditure) over the latest five "
        "consecutive fiscal years"
    ),
    BaseMethod.NORMALIZED: (
        "mean of (free cash flow / revenue) over the latest five consecutive fiscal years "
        "x trailing-twelve-month revenue"
    ),
}
AVERAGE_YEARS = {BaseMethod.THREE_YEAR_AVERAGE: 3, BaseMethod.FIVE_YEAR_AVERAGE: 5}


@dataclass(frozen=True)
class BasePolicy:
    """The policy and checks a run's bases were worked out with, recorded with the run."""

    policy_version: str
    checks_version: str
    primary: BaseMethod

    def canonical(self) -> dict[str, str]:
        return {
            "policy_version": self.policy_version,
            "checks_version": self.checks_version,
            "primary": self.primary.value,
        }


CURRENT_POLICY = BasePolicy(BASE_POLICY_VERSION, CHECKS_VERSION, PRIMARY)


class Severity(StrEnum):
    WARNING = "warning"
    """Read before relying on a base that includes the year."""
    BLOCKING = "blocking"
    """An average or a normalised margin cannot span it."""


@dataclass(frozen=True)
class Flag:
    code: str
    severity: Severity
    subject: str
    """What it is about: "FY2024", or "FY2023 to FY2024" for two consecutive years."""
    period_end: date
    """The end of the (later) fiscal year or period it is about."""
    message: str


class Comparability(StrEnum):
    COMPARABLE = "comparable"
    BREAK = "possible_structural_break"
    UNKNOWN = "unknown"
    """Neither revenue nor total assets is available for both years."""


@dataclass(frozen=True)
class Boundary:
    """Whether two consecutive fiscal years can be averaged together."""

    earlier: str
    later: str
    period_end: date
    """The later year's end."""
    revenue_change: Decimal | None
    """Later / earlier - 1; ``None`` when not available for both years."""
    total_assets_change: Decimal | None
    outcome: Comparability
    reason: str


@dataclass(frozen=True)
class YearCashFlow:
    """One fiscal year's figures for the checks: an input, or why it is not available."""

    label: str
    period: PeriodKey
    found: dict[str, InputUsed | UnresolvedInput]
    """Operating cash flow, capital expenditure, revenue and profit after tax for the year;
    total assets at its end."""

    def value(self, concept: str) -> Decimal | None:
        found = self.found[concept]
        return found.value if isinstance(found, InputUsed) else None

    @property
    def free_cash_flow(self) -> Decimal | None:
        flows = [self.value(c) for c in CASH_FLOW]
        return None if None in flows else sum((v for v in flows if v is not None), Decimal(0))

    def problem(self, concepts: Iterable[str]) -> UnresolvedInput | None:
        return next((f for c in concepts if isinstance(f := self.found[c], UnresolvedInput)), None)


@dataclass(frozen=True)
class BasePeriod:
    """One period a base adds up, and what it counts for."""

    label: str
    period: PeriodKey
    weight: Decimal
    """+1 or -1 for the trailing twelve months; 1 / years for an average (of the margin,
    for the normalised base); 1 for the last fiscal year."""
    operating_cash_flow: InputUsed
    capital_expenditure: InputUsed
    revenue: InputUsed | None = None
    """The normalised base only."""

    @property
    def free_cash_flow(self) -> Decimal:
        return self.operating_cash_flow.value + self.capital_expenditure.value

    @property
    def inputs(self) -> tuple[InputUsed, ...]:
        found = (self.operating_cash_flow, self.capital_expenditure, self.revenue)
        return tuple(i for i in found if i is not None)


@dataclass(frozen=True)
class FcfBase:
    method: BaseMethod
    status: MetricStatus
    label: str
    """The periods it covers, e.g. "FY2023 to FY2025" or "12 months to 2026-03-31"."""
    period: PeriodKey | None
    """The period the base stands for: the year, the twelve months, or the window."""
    amount: Decimal | None = None
    """The free cash flow grown; kept when the base is blocked for being zero or negative."""
    periods: tuple[BasePeriod, ...] = ()
    """Empty when the base is blocked for a missing or unusable period."""
    reason_code: str | None = None
    reason: str | None = None
    trailing_revenue: InputUsed | None = None
    normalized_margin: Decimal | None = None
    flags: tuple[Flag, ...] = ()
    """The checks on the years and boundaries the base spans."""
    boundaries: tuple[Boundary, ...] = ()
    primary: bool = False

    @property
    def name(self) -> str:
        return BASE_NAMES[self.method]

    @property
    def formula(self) -> str:
        return BASE_FORMULAS[self.method]

    @property
    def inputs(self) -> tuple[InputUsed, ...]:
        found = [i for p in self.periods for i in p.inputs]
        if self.trailing_revenue is not None:
            found.append(self.trailing_revenue)
        return tuple(found)

    @property
    def provisional(self) -> bool:
        return any(i.third_party for i in self.inputs)

    def canonical(self) -> dict[str, object]:
        """What the base is and was worked out from, as plain data, for fingerprints."""
        return {
            "method": self.method.value,
            "status": self.status.value,
            "label": self.label,
            "amount": None if self.amount is None else str(self.amount),
            "reason": f"{self.reason_code}|{self.reason}",
            "primary": self.primary,
            "periods": [
                f"{p.label}|{p.weight}|{p.operating_cash_flow.value}|{p.capital_expenditure.value}"
                f"|{p.revenue.value if p.revenue else None}"
                for p in self.periods
            ],
            "inputs": [
                f"{i.concept}|{i.value}|{i.period[1]}|{i.period[2]}|"
                f"{','.join(sorted(map(str, i.fact_ids)))}|"
                f"{','.join(sorted(map(str, i.observation_ids)))}"
                for i in self.inputs
            ],
            "normalized_margin": None
            if self.normalized_margin is None
            else str(self.normalized_margin),
            "flags": [f"{f.code}|{f.subject}|{f.message}" for f in self.flags],
            "boundaries": [f"{b.outcome.value}|{b.reason}" for b in self.boundaries],
        }

    @property
    def selection(self) -> str:
        if self.primary:
            return (
                f"Primary (policy {BASE_POLICY_VERSION}): the discounted cash flow's value is "
                "the one on this base, the last fiscal year as since model-0.1.0, until the "
                "owner approves a rule to choose another"
            )
        return (
            f"Alternative (policy {BASE_POLICY_VERSION}): for comparison only, not the "
            "discounted cash flow's value"
        )


@dataclass(frozen=True)
class CashFlowAnalysis:
    years: tuple[YearCashFlow, ...]
    """The latest ``CHECKED_YEARS`` fiscal years, oldest first; empty without a fiscal year."""
    boundaries: tuple[Boundary, ...]
    flags: tuple[Flag, ...]
    bases: tuple[FcfBase, ...]
    """One per ``BaseMethod``, in that order."""


def _divide(numerator: Decimal, denominator: Decimal) -> Decimal:
    with localcontext() as context:
        context.prec = 34
        return numerator / denominator


def _quantize(value: Decimal) -> Decimal:
    return value.quantize(PLACES, rounding=ROUND_HALF_EVEN)


def _mean(values: Sequence[Decimal]) -> Decimal:
    return _divide(sum(values, Decimal(0)), Decimal(len(values)))


def _median(values: Sequence[Decimal]) -> Decimal:
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return _divide(ordered[middle - 1] + ordered[middle], Decimal(2))


def _millions(value: Decimal) -> str:
    return f"PKR {value / MILLION:,.1f}m"


def _times(value: Decimal) -> str:
    return f"{value:,.2f}x"


def _change(value: Decimal) -> str:
    return f"{value:+.1%}"


def _year_end(year: int, year_end_month: int) -> date:
    return date(year, year_end_month, calendar.monthrange(year, year_end_month)[1])


def _fiscal_year(end: date, year_end_month: int) -> PeriodKey:
    """The standard fiscal year ending on ``end``."""
    return (PeriodType.ANNUAL, fiscal_year_start(end, year_end_month), end)


def _label(period: PeriodKey, year_end_month: int) -> str:
    return fiscal_label(period[0], period[1], period[2], year_end_month)


def _resolve(facts: FactSet, concept: str, period: PeriodKey) -> InputUsed | UnresolvedInput:
    try:
        return facts.resolve(concept, period)
    except UnresolvedInput as exc:
        return exc


def _last_year(facts: FactSet, on_or_before: date) -> PeriodKey | None:
    """The last fiscal year with cash flow by ``on_or_before``, as the last-fiscal-year base
    finds it (``last_fiscal_year_inputs``)."""
    years = [
        p for p in facts.periods(CASH_FLOW) if p[0] is PeriodType.ANNUAL and p[2] <= on_or_before
    ]
    return max(years, key=lambda p: p[2]) if years else None


def _years(facts: FactSet, last: PeriodKey, year_end_month: int) -> tuple[YearCashFlow, ...]:
    """The standard fiscal years ending with ``last``'s, oldest first."""
    found: list[YearCashFlow] = []
    for back in range(CHECKED_YEARS - 1, -1, -1):
        period = _fiscal_year(_year_end(last[2].year - back, year_end_month), year_end_month)
        end = (PeriodType.INSTANT, None, period[2])
        found.append(
            YearCashFlow(
                _label(period, year_end_month),
                period,
                {c: _resolve(facts, c, period) for c in (*CASH_FLOW, REVENUE, PROFIT_AFTER_TAX)}
                | {TOTAL_ASSETS: _resolve(facts, TOTAL_ASSETS, end)},
            )
        )
    return tuple(found)


def _irregular(
    facts: FactSet, years: Sequence[YearCashFlow], year_end_month: int
) -> tuple[Flag, ...]:
    """Annual cash flow periods in the years' span that are not standard fiscal years (a
    changed year end, a long or short year): no average can mix them with the others."""
    if not years:
        return ()
    standard = {y.period for y in years}
    start = years[0].period[1] or years[0].period[2]
    end = years[-1].period[2]
    return tuple(
        Flag(
            "irregular_period",
            Severity.BLOCKING,
            f"{(p[1] or p[2]).isoformat()} to {p[2].isoformat()}",
            p[2],
            f"cash flow is reported for {(p[1] or p[2]).isoformat()} to {p[2].isoformat()}, "
            f"which is not a fiscal year ending in month {year_end_month}: not comparable "
            "with the other years",
        )
        for p in sorted(facts.periods(CASH_FLOW), key=lambda p: p[2])
        if p[0] is PeriodType.ANNUAL and start <= p[2] <= end and p not in standard
    )


def _ratio_change(earlier: YearCashFlow, later: YearCashFlow, concept: str) -> Decimal | None:
    before, after = earlier.value(concept), later.value(concept)
    if before is None or after is None or before <= 0 or after <= 0:
        return None
    return _divide(after, before)


def _step(ratio: Decimal | None, threshold: Decimal) -> bool:
    return ratio is not None and (ratio >= threshold or ratio <= 1 / threshold)


def _boundary(earlier: YearCashFlow, later: YearCashFlow) -> Boundary:
    """Whether two consecutive years are comparable (CHECKS_VERSION).

    A possible structural break (an acquisition, a merger, a change in what is
    consolidated) shows as a step in total assets. A step in revenue alone, with
    total assets steady, is taken as prices or volumes moving, not the business
    changing; a step in revenue when total assets are not available for both years
    cannot be told apart, so it counts as a break. With neither figure for both
    years, comparability is unknown.
    """
    revenue = _ratio_change(earlier, later, REVENUE)
    assets = _ratio_change(earlier, later, TOTAL_ASSETS)
    said = [
        f"{name} {_change(ratio - 1)}"
        for name, ratio in (("revenue", revenue), ("total assets", assets))
        if ratio is not None
    ]
    missing = [
        name for name, ratio in (("revenue", revenue), ("total assets", assets)) if ratio is None
    ]
    changes = ", ".join(said)
    if revenue is None and assets is None:
        outcome = Comparability.UNKNOWN
        reason = (
            f"neither revenue nor total assets is available (and positive) for both "
            f"{earlier.label} and {later.label}, so whether they are comparable cannot be tested"
        )
    elif _step(assets, TOTAL_ASSETS_STEP):
        outcome = Comparability.BREAK
        reason = (
            f"possible structural break from {earlier.label} to {later.label}: {changes} "
            f"(flagged at {_step_text(TOTAL_ASSETS_STEP)} in total assets)"
        )
    elif _step(revenue, REVENUE_STEP) and assets is None:
        outcome = Comparability.BREAK
        reason = (
            f"possible structural break from {earlier.label} to {later.label}: {changes} "
            f"(flagged at {_step_text(REVENUE_STEP)}), and total assets are not available for "
            "both years to tell a change in prices or volumes from a change in the business"
        )
    else:
        outcome = Comparability.COMPARABLE
        reason = f"{earlier.label} to {later.label}: {changes}"
        if _step(revenue, REVENUE_STEP):
            reason += (
                f"; revenue moved {_step_text(REVENUE_STEP)} or more while total assets did "
                "not, taken as prices or volumes rather than a structural change"
            )
        if missing:
            reason += f"; {' and '.join(missing)} not available for both years"
    return Boundary(
        earlier.label,
        later.label,
        later.period[2],
        None if revenue is None else _quantize(revenue - 1),
        None if assets is None else _quantize(assets - 1),
        outcome,
        reason,
    )


def _step_text(threshold: Decimal) -> str:
    return f"+{threshold - 1:.0%} / -{1 - 1 / threshold:.0%}"


def _boundary_flags(boundaries: Iterable[Boundary]) -> list[Flag]:
    flags: list[Flag] = []
    for b in boundaries:
        subject = f"{b.earlier} to {b.later}"
        if b.outcome is Comparability.BREAK:
            flags.append(
                Flag("structural_break", Severity.BLOCKING, subject, b.period_end, b.reason)
            )
        elif b.outcome is Comparability.UNKNOWN:
            flags.append(
                Flag("comparability_unknown", Severity.BLOCKING, subject, b.period_end, b.reason)
            )
        elif b.revenue_change is not None and _step(b.revenue_change + 1, REVENUE_STEP):
            flags.append(Flag("revenue_step", Severity.WARNING, subject, b.period_end, b.reason))
    return flags


def _year_flags(years: Sequence[YearCashFlow]) -> list[Flag]:
    """Unusual free cash flow, capital expenditure intensity and cash against profit."""
    flags: list[Flag] = []
    for position, year in enumerate(years):
        fcf = year.free_cash_flow
        if fcf is None:
            continue
        end = year.period[2]

        def flag(code: str, message: str, *, at: YearCashFlow = year, ends: date = end) -> None:
            flags.append(Flag(code, Severity.WARNING, at.label, ends, message))

        if fcf <= 0:
            flag(
                "negative_fcf",
                f"{year.label} free cash flow is {_millions(fcf)} (operating cash flow "
                f"{_millions(year.value(OPERATING_CASH_FLOW) or Decimal(0))}, capital "
                f"expenditure {_millions(year.value(CAPITAL_EXPENDITURE) or Decimal(0))})",
            )
        else:
            others = [
                v
                for other in years
                if other is not year and (v := other.free_cash_flow) is not None
            ]
            median = _median(others) if len(others) >= UNUSUAL_MIN_OTHER_YEARS else None
            if median is not None and median > 0:
                ratio = _divide(fcf, median)
                if ratio >= UNUSUAL_HIGH or ratio <= UNUSUAL_LOW:
                    high = ratio >= UNUSUAL_HIGH
                    flag(
                        "unusually_high_fcf" if high else "unusually_low_fcf",
                        f"{year.label} free cash flow {_millions(fcf)} is {_times(ratio)} the "
                        f"median of the other {len(others)} years checked ({_millions(median)}; "
                        f"flagged at {_times(UNUSUAL_HIGH if high else UNUSUAL_LOW)} "
                        f"{'or more' if high else 'or less'})",
                    )
        profit = year.value(PROFIT_AFTER_TAX)
        if profit is not None:
            if profit <= 0 < fcf:
                flag(
                    "fcf_profit_divergence",
                    f"{year.label} free cash flow is {_millions(fcf)} against a loss after tax "
                    f"of {_millions(profit)}",
                )
            elif profit > 0:
                ratio = _divide(fcf, profit)
                if ratio < FCF_TO_PROFIT_LOW or ratio > FCF_TO_PROFIT_HIGH:
                    flag(
                        "fcf_profit_divergence",
                        f"{year.label} free cash flow {_millions(fcf)} is {_times(ratio)} profit "
                        f"after tax ({_millions(profit)}; flagged below "
                        f"{_times(FCF_TO_PROFIT_LOW)} or above {_times(FCF_TO_PROFIT_HIGH)})",
                    )
        if position:
            earlier = years[position - 1]
            now, before = _intensity(year), _intensity(earlier)
            if now is not None and before is not None and _intensity_step(before, now):
                flag(
                    "capex_intensity_change",
                    f"capital expenditure was {now:.1%} of revenue in {year.label} against "
                    f"{before:.1%} in {earlier.label} (flagged when it doubles or halves and "
                    f"moves by {CAPEX_INTENSITY_MIN_CHANGE:.0%} of revenue or more)",
                )
    return flags


def _intensity(year: YearCashFlow) -> Decimal | None:
    capex, revenue = year.value(CAPITAL_EXPENDITURE), year.value(REVENUE)
    if capex is None or revenue is None or revenue <= 0:
        return None
    return _divide(-capex, revenue)


def _intensity_step(before: Decimal, now: Decimal) -> bool:
    if abs(now - before) < CAPEX_INTENSITY_MIN_CHANGE:
        return False
    if before <= 0:
        return True
    ratio = _divide(now, before)
    return ratio >= CAPEX_INTENSITY_STEP or ratio <= 1 / CAPEX_INTENSITY_STEP


BOUNDARY_CODES = frozenset({"structural_break", "comparability_unknown", "revenue_step"})
"""Flags about two consecutive years; the others are about one year or one period."""


def _within(flags: Iterable[Flag], first: date, last: date) -> tuple[Flag, ...]:
    """The flags about the fiscal years ending from ``first`` to ``last``, and about the
    boundaries between them (not the one into the first year)."""
    return tuple(
        f
        for f in flags
        if (first < f.period_end if f.code in BOUNDARY_CODES else first <= f.period_end)
        and f.period_end <= last
    )


@dataclass(frozen=True)
class _Checked:
    """The checks a base carries, computed or blocked."""

    flags: tuple[Flag, ...] = ()
    boundaries: tuple[Boundary, ...] = ()


UNCHECKED = _Checked()


def _blocked(
    method: BaseMethod,
    label: str,
    period: PeriodKey | None,
    code: str,
    reason: str,
    *,
    checked: _Checked = UNCHECKED,
) -> FcfBase:
    return FcfBase(
        method,
        MetricStatus.BLOCKED,
        label,
        period,
        reason_code=code,
        reason=reason,
        flags=checked.flags,
        boundaries=checked.boundaries,
    )


def _computed(base: FcfBase, *, what: str, checked: _Checked = UNCHECKED) -> FcfBase:
    """``base`` (with its method, label, period, amount and periods) as computed, or blocked
    when it is zero or negative, with its amount kept for comparison."""
    amount = base.amount
    if amount is None:
        raise ValueError("a computed base needs its amount")
    kept = replace(base, flags=checked.flags, boundaries=checked.boundaries)
    if amount <= 0:
        return replace(
            kept,
            status=MetricStatus.BLOCKED,
            reason_code="negative_base",
            reason=f"{what} is {amount:,}; a discounted cash flow from a zero or negative base "
            "is not meaningful",
        )
    return replace(kept, status=MetricStatus.COMPUTED)


def _last_fiscal_year(
    facts: FactSet, on_or_before: date, year_end_month: int, flags: Sequence[Flag]
) -> FcfBase:
    """The base as before dcf-base-0.1.0: same inputs, reasons and messages."""
    method = BaseMethod.LAST_FISCAL_YEAR
    try:
        year, (ocf, capex) = last_fiscal_year_inputs(facts, CASH_FLOW, on_or_before)
    except UnresolvedInput as exc:
        last = _last_year(facts, on_or_before)
        label = _label(last, year_end_month) if last else "last fiscal year"
        return _blocked(method, label, last, exc.code, exc.message)
    label = _label(year, year_end_month)
    period = BasePeriod(label, year, Decimal(1), ocf, capex)
    return _computed(
        FcfBase(method, MetricStatus.COMPUTED, label, year, period.free_cash_flow, (period,)),
        what=f"free cash flow for the fiscal year to {year[2].isoformat()}",
        checked=_Checked(
            tuple(f for f in flags if f.period_end == year[2] and f.code not in BOUNDARY_CODES)
        ),
    )


def _trailing(facts: FactSet, on_or_before: date, year_end_month: int) -> FcfBase:
    method = BaseMethod.TRAILING_TWELVE_MONTHS
    latest = latest_cumulative(facts, CASH_FLOW, on_or_before, year_end_month)
    if latest is None:
        return _blocked(
            method,
            "trailing twelve months",
            None,
            "missing_input",
            "no operating cash flow or capital expenditure from a fiscal year start before the "
            "price date",
        )
    end = latest[2]
    periods: tuple[PeriodKey, ...]
    weights: tuple[Decimal, ...]
    if latest[0] is PeriodType.ANNUAL:
        periods, weights, period = (latest,), (Decimal(1),), latest
        label = _label(latest, year_end_month)
    else:
        periods, weights = trailing_parts(latest), (Decimal(1), Decimal(1), Decimal(-1))
        period, label = trailing_period(end), f"12 months to {end.isoformat()}"
    later = sorted(
        {
            p[2]
            for p in facts.periods(CASH_FLOW)
            if p[0] is not PeriodType.INSTANT and end < p[2] <= on_or_before
        }
    )
    flags = (
        (
            Flag(
                "later_periods_not_used",
                Severity.WARNING,
                label,
                end,
                f"cash flow for periods to {later[-1].isoformat()} is in the data but not as a "
                f"year to date, so the trailing twelve months end at {end.isoformat()}",
            ),
        )
        if later
        else ()
    )
    used: list[BasePeriod] = []
    for part, weight in zip(periods, weights, strict=True):
        found = [_resolve(facts, c, part) for c in CASH_FLOW]
        problem = next((f for f in found if isinstance(f, UnresolvedInput)), None)
        if problem is not None:
            return _blocked(
                method,
                label,
                period,
                problem.code,
                f"the trailing twelve months are the fiscal year to {end.isoformat()}: "
                f"{problem.message}"
                if latest[0] is PeriodType.ANNUAL
                else f"the trailing twelve months to {end.isoformat()} need the year to date, "
                f"the last fiscal year and the same months a year earlier: {problem.message}",
                checked=_Checked(flags),
            )
        ocf, capex = (f for f in found if isinstance(f, InputUsed))
        used.append(BasePeriod(_label(part, year_end_month), part, weight, ocf, capex))
    amount = sum((p.weight * p.free_cash_flow for p in used), Decimal(0))
    return _computed(
        FcfBase(method, MetricStatus.COMPUTED, label, period, amount, tuple(used)),
        what=f"free cash flow for the {label}",
        checked=_Checked(flags),
    )


@dataclass(frozen=True)
class _Window:
    """The latest ``count`` fiscal years, and what stops averaging them."""

    method: BaseMethod
    years: tuple[YearCashFlow, ...]
    boundaries: tuple[Boundary, ...]
    flags: tuple[Flag, ...]
    label: str
    period: PeriodKey

    def problem(self, concepts: tuple[str, ...]) -> FcfBase | None:
        """The base blocked for a missing period, an irregular one, or a boundary that is not
        comparable, in that order; ``None`` when the years can be used together."""
        checked = self.checked
        for year in self.years:
            if (problem := year.problem(concepts)) is not None:
                code = "missing_period" if problem.code == "missing_input" else problem.code
                return _blocked(
                    self.method,
                    self.label,
                    self.period,
                    code,
                    f"{year.label}: {problem.message}; the base needs every one of "
                    f"{self.label}, and an older year never stands in",
                    checked=checked,
                )
        irregular = [f for f in self.flags if f.code == "irregular_period"]
        if irregular:
            return _blocked(
                self.method,
                self.label,
                self.period,
                "incompatible_period",
                irregular[0].message,
                checked=checked,
            )
        for b in self.boundaries:
            if b.outcome is not Comparability.COMPARABLE:
                code = (
                    "structural_break"
                    if b.outcome is Comparability.BREAK
                    else "comparability_unknown"
                )
                return _blocked(
                    self.method,
                    self.label,
                    self.period,
                    code,
                    f"{b.reason}; a base is never averaged across years not shown comparable",
                    checked=checked,
                )
        return None

    @property
    def checked(self) -> _Checked:
        return _Checked(self.flags, self.boundaries)


def _window(
    method: BaseMethod,
    count: int,
    years: tuple[YearCashFlow, ...],
    boundaries: tuple[Boundary, ...],
    flags: tuple[Flag, ...],
) -> _Window:
    chosen = years[-count:]
    start, end = chosen[0].period[2], chosen[-1].period[2]
    inside = tuple(b for b in boundaries if start < b.period_end <= end)
    first = chosen[0].period[1] or start
    irregular = tuple(f for f in flags if f.code == "irregular_period" and first <= f.period_end)
    return _Window(
        method,
        chosen,
        inside,
        tuple(dict.fromkeys((*irregular, *_within(flags, start, end)))),
        f"{chosen[0].label} to {chosen[-1].label}",
        (PeriodType.ANNUAL, first, end),
    )


def _no_years(method: BaseMethod, last: PeriodKey | None, year_end_month: int) -> FcfBase | None:
    """The base blocked when the last fiscal year is missing or is not a standard one."""
    if last is None:
        return _blocked(
            method,
            BASE_NAMES[method].lower(),
            None,
            "missing_input",
            "no fiscal year with net_cash_from_operating_activities, capital_expenditure "
            "before the price date",
        )
    if last != _fiscal_year(last[2], year_end_month):
        return _blocked(
            method,
            _label(last, year_end_month),
            last,
            "incompatible_period",
            f"the last fiscal year's cash flow is for {(last[1] or last[2]).isoformat()} to "
            f"{last[2].isoformat()}, not a fiscal year ending in month {year_end_month}",
        )
    return None


def _average(window: _Window) -> FcfBase:
    if (blocked := window.problem(CASH_FLOW)) is not None:
        return blocked
    weight = _divide(Decimal(1), Decimal(len(window.years)))
    periods = tuple(_base_period(y, weight) for y in window.years)
    amount = _quantize(_mean([p.free_cash_flow for p in periods]))
    return _computed(
        FcfBase(window.method, MetricStatus.COMPUTED, window.label, window.period, amount, periods),
        what=f"the average free cash flow for {window.label}",
        checked=window.checked,
    )


def _base_period(year: YearCashFlow, weight: Decimal, *, revenue: bool = False) -> BasePeriod:
    ocf, capex, sales = (year.found[c] for c in (*CASH_FLOW, REVENUE))
    if not isinstance(ocf, InputUsed) or not isinstance(capex, InputUsed):
        raise TypeError(f"{year.label} has no free cash flow")  # the window checked it
    if revenue and not isinstance(sales, InputUsed):
        raise TypeError(f"{year.label} has no revenue")
    return BasePeriod(
        year.label,
        year.period,
        weight,
        ocf,
        capex,
        sales if revenue and isinstance(sales, InputUsed) else None,
    )


def _trailing_revenue(
    facts: FactSet, on_or_before: date, year_end_month: int
) -> InputUsed | UnresolvedInput:
    latest = latest_cumulative(facts, (REVENUE,), on_or_before, year_end_month)
    if latest is None:
        return UnresolvedInput("missing_input", "no revenue from a fiscal year start")
    if latest[0] is PeriodType.ANNUAL:
        return _resolve(facts, REVENUE, latest)
    try:
        parts = tuple(facts.resolve(REVENUE, p) for p in trailing_parts(latest))
    except UnresolvedInput as exc:
        return UnresolvedInput(
            exc.code,
            f"trailing revenue to {latest[2].isoformat()} needs the year to date, the last "
            f"fiscal year and the same months a year earlier: {exc.message}",
        )
    return combine(
        REVENUE,
        parts,
        (1, 1, -1),
        trailing_period(latest[2]),
        "year-to-date revenue + last fiscal year revenue - same months a year earlier",
    )


def _normalized(
    window: _Window, revenue: InputUsed | UnresolvedInput, year_end_month: int
) -> FcfBase:
    method = window.method
    if (blocked := window.problem((*CASH_FLOW, REVENUE))) is not None:
        return blocked
    checked = window.checked
    loss = next((y for y in window.years if (y.value(REVENUE) or 0) <= 0), None)
    if loss is not None:
        return _blocked(
            method,
            window.label,
            window.period,
            "non_positive_revenue",
            f"{loss.label} revenue is {loss.value(REVENUE)}; a margin on it is not meaningful",
            checked=checked,
        )
    if isinstance(revenue, UnresolvedInput):
        return _blocked(
            method, window.label, window.period, revenue.code, revenue.message, checked=checked
        )
    if revenue.period[2] < window.period[2]:
        return _blocked(
            method,
            window.label,
            window.period,
            "missing_period",
            f"the latest revenue ends {revenue.period[2].isoformat()}, before the last fiscal "
            f"year ({window.years[-1].label}); older revenue never stands in",
            checked=checked,
        )
    weight = _divide(Decimal(1), Decimal(len(window.years)))
    periods = tuple(_base_period(y, weight, revenue=True) for y in window.years)
    margin = _quantize(
        _mean([_divide(p.free_cash_flow, p.revenue.value) for p in periods if p.revenue])
    )
    with localcontext() as context:
        context.prec = 34
        amount = _quantize(margin * revenue.value)
    period_label = (
        _label(revenue.period, year_end_month)
        if revenue.period[0] is PeriodType.ANNUAL and revenue.derived_from is None
        else f"12 months to {revenue.period[2].isoformat()}"
    )
    label = f"{window.label} margin x revenue, {period_label}"
    return _computed(
        FcfBase(
            method,
            MetricStatus.COMPUTED,
            label,
            revenue.period,
            amount,
            periods,
            trailing_revenue=revenue,
            normalized_margin=margin,
        ),
        what=f"normalised free cash flow ({margin:.2%} of revenue {period_label})",
        checked=checked,
    )


def analyse(
    facts: FactSet, *, on_or_before: date, year_end_month: int, policy: BasePolicy = CURRENT_POLICY
) -> CashFlowAnalysis:
    """Every base, with the checks on the latest fiscal years, from inputs dated by
    ``on_or_before``. ``policy`` names the primary base."""
    last = _last_year(facts, on_or_before)
    standard = last is not None and last == _fiscal_year(last[2], year_end_month)
    # Without a standard last fiscal year there is no run of years to check.
    years = _years(facts, last, year_end_month) if last is not None and standard else ()
    # Only years that both have free cash flow can be averaged, so only they are compared.
    boundaries = tuple(
        _boundary(a, b)
        for a, b in itertools.pairwise(years)
        if a.free_cash_flow is not None and b.free_cash_flow is not None
    )
    flags = (
        *_irregular(facts, years, year_end_month),
        *sorted(
            (*_year_flags(years), *_boundary_flags(boundaries)),
            key=lambda f: (f.period_end, f.code),
        ),
    )
    bases: list[FcfBase] = [
        _last_fiscal_year(facts, on_or_before, year_end_month, flags),
        _trailing(facts, on_or_before, year_end_month),
    ]
    for method in (
        BaseMethod.THREE_YEAR_AVERAGE,
        BaseMethod.FIVE_YEAR_AVERAGE,
        BaseMethod.NORMALIZED,
    ):
        if (blocked := _no_years(method, last, year_end_month)) is not None:
            bases.append(blocked)
            continue
        if method is BaseMethod.NORMALIZED:
            window = _window(method, NORMALIZED_YEARS, years, boundaries, flags)
            bases.append(
                _normalized(
                    window, _trailing_revenue(facts, on_or_before, year_end_month), year_end_month
                )
            )
        else:
            window = _window(method, AVERAGE_YEARS[method], years, boundaries, flags)
            bases.append(_average(window))
    marked = tuple(_mark_primary(b, policy) for b in bases)
    return CashFlowAnalysis(years, boundaries, flags, marked)


def _mark_primary(base: FcfBase, policy: BasePolicy) -> FcfBase:
    return replace(base, primary=True) if base.method is policy.primary else base
