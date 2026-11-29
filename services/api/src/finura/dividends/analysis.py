"""Dividend analysis: dividends per fiscal year, payout, cover, yield and consistency.

Pure functions over third-party inputs, so every result is provisional:

- dated cash dividends (the owner's market database), which say when a
  dividend went ex but not which fiscal year it was declared for;
- scstrade's distributions for each fiscal year it covers: the cash dividend
  declared for the year, and any bonus or right issue, as percentages of
  face value;
- annual EPS (a verified fact, else a third-party figure) and the latest
  final share price.

**Fiscal year of a dividend.** A fiscal year's dividends are its interims and
the final declared with its annual results, which goes ex after the year ends.
They are found as the run of consecutive dividends (in ex-date order), going
ex from the year's start to ``FINAL_DIVIDEND_MONTHS`` after its end (those
after the end on a single ex-date: the final), whose sum is exactly scstrade's
total for the year. The first covered year's run may start anywhere (when
several add up, the one run ending with a final, after the year end, is taken);
each later year's starts where the previous one ended, so no dividend is
skipped. A year with no exact, unique run is ``unmatched`` and
nothing is calculated for it. Dividends after the last covered year are shown
for the next year as ``unconfirmed``.

**Bonus issues.** Per-share figures are restated to today's share count. A
bonus issue declared for year Y is taken as issued after Y's dividends went
ex and before Y's EPS was reported (EPS is restated for it; MARI's 800% bonus
for FY2024 fits its profit), so it divides the dividends of Y and earlier
years and the EPS of years before Y. Right issues are not adjusted for; a
year before one carries a warning.
"""

import calendar
import itertools
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_EVEN, Decimal, localcontext
from enum import StrEnum

from finura.calculations.engine import FactSet, InputUsed, UnresolvedInput
from finura.financials.enums import PeriodType
from finura.valuation.engine import resolve_eps

ANALYSIS_VERSION = "div-0.1.0"
"""Bump whenever a rule changes."""

FINAL_DIVIDEND_MONTHS = 6
"""How long after a fiscal year ends its final dividend may go ex."""
PLACES = Decimal("1e-10")
_HUNDRED = Decimal(100)


class Attribution(StrEnum):
    MATCHED = "matched"
    """Dividends found that add up exactly to the source's total for the year."""
    UNMATCHED = "unmatched"
    """No exact, unique run of dividends adds up to the source's total."""
    UNCONFIRMED = "unconfirmed"
    """Dividends since the last year the source covers, not checked against a total.

    The year may have ended, and once the following year's interims go ex they
    are counted here too, so nothing is calculated from it."""


@dataclass(frozen=True)
class DatedDividend:
    event_id: uuid.UUID
    ex_date: date
    dividend_per_share: Decimal


@dataclass(frozen=True)
class YearDistributions:
    """scstrade's distributions for one fiscal year, as percentages of face value."""

    fiscal_year: int
    cash_dividend_percent: Decimal
    bonus_percent: Decimal
    right_percent: Decimal
    observation_ids: tuple[uuid.UUID, ...]


@dataclass(frozen=True)
class FiscalYear:
    label: str
    start: date
    end: date

    @property
    def period(self) -> tuple[PeriodType, date, date]:
        return (PeriodType.ANNUAL, self.start, self.end)


@dataclass(frozen=True)
class YearAnalysis:
    year: FiscalYear
    attribution: Attribution
    dividends: tuple[DatedDividend, ...]
    dividend_per_share: Decimal | None
    """As declared, on the share count of the time; ``None`` when unmatched."""
    source_total_per_share: Decimal | None
    bonus_percent: Decimal | None
    right_percent: Decimal | None
    adjustment_factor: Decimal
    """Bonus issues since the dividends: per-share figures are divided by this."""
    dividend_per_share_adjusted: Decimal | None
    eps: InputUsed | None
    eps_adjusted: Decimal | None
    payout_ratio: Decimal | None
    dividend_cover: Decimal | None
    reasons: tuple[str, ...]
    """Why a figure is missing, and warnings (right issues)."""
    distribution_observation_ids: tuple[uuid.UUID, ...]


@dataclass(frozen=True)
class Summary:
    latest_fiscal_year: str | None
    """The last complete, matched fiscal year."""
    dividend_yield: Decimal | None
    """That year's adjusted dividend per share over the latest final price."""
    dividend_yield_reason: str | None
    years_covered: int
    """Complete fiscal years the source covers."""
    years_matched: int
    years_paid: int
    """Matched years with a dividend."""
    consecutive_years: int
    """Matched years with a dividend, counting back from the latest."""
    cuts: int
    """Matched years whose adjusted dividend fell from the year before."""
    growth_rate: Decimal | None
    """Compound yearly growth of the adjusted dividend over the matched years."""
    growth_from: str | None
    growth_to: str | None
    growth_reason: str | None


@dataclass(frozen=True)
class DividendAnalysis:
    years: tuple[YearAnalysis, ...]
    summary: Summary


def _quantize(value: Decimal) -> Decimal:
    return value.quantize(PLACES, rounding=ROUND_HALF_EVEN)


def _divide(numerator: Decimal, denominator: Decimal) -> Decimal:
    with localcontext() as context:
        context.prec = 34
        return numerator / denominator


def _restated(value: Decimal, factor: Decimal) -> Decimal:
    """A per-share figure on today's share count: exact when no bonus issue came since."""
    return value if factor == 1 else _quantize(_divide(value, factor))


def fiscal_year(year: int, year_end_month: int) -> FiscalYear:
    """Fiscal year ``year`` ends in calendar ``year`` (a June company's FY2026: 30 Jun 2026)."""
    end = date(year, year_end_month, calendar.monthrange(year, year_end_month)[1])
    previous_end = date(year - 1, year_end_month, calendar.monthrange(year - 1, year_end_month)[1])
    return FiscalYear(f"FY{year}", previous_end + timedelta(days=1), end)


def _month_end_after(day: date, months: int) -> date:
    """The last day of the month ``months`` after ``day``'s (fiscal years end on a month end)."""
    month = day.month - 1 + months
    year, month = day.year + month // 12, month % 12 + 1
    return date(year, month, calendar.monthrange(year, month)[1])


def _runs(
    dividends: Sequence[DatedDividend],
    first: int,
    year: FiscalYear,
    total: Decimal,
    *,
    anchored: bool,
) -> list[tuple[int, int]]:
    """Runs ``[i, j)`` of consecutive dividends in the year's window that add up to ``total``.

    Dividends going ex after the year ends must share one ex-date: the final,
    declared with the annual results. A later one is the next year's interim.
    """
    last_ex = _month_end_after(year.end, FINAL_DIVIDEND_MONTHS)

    def in_window(d: DatedDividend) -> bool:
        return year.start <= d.ex_date <= last_ex

    starts = [first] if anchored else range(first, len(dividends))
    if total == 0:
        # No dividend for the year: an empty run before its first dividend.
        later = [i for i in range(first, len(dividends)) if dividends[i].ex_date >= year.start]
        position = first if anchored else (later[0] if later else len(dividends))
        return [(position, position)]
    found: list[tuple[int, int]] = []
    for i in starts:
        running = Decimal(0)
        final: date | None = None
        for j in range(i, len(dividends)):
            dividend = dividends[j]
            if not in_window(dividend):
                break
            if dividend.ex_date > year.end:
                if final is not None and dividend.ex_date != final:
                    break
                final = dividend.ex_date
            running += dividend.dividend_per_share
            if running == total:
                found.append((i, j + 1))
            if running >= total:
                break
    return found


def _bonus_factors(
    distributions: Sequence[YearDistributions],
) -> dict[int, tuple[Decimal, Decimal]]:
    """Per fiscal year: (factor for its dividends, factor for its EPS)."""
    factors: dict[int, tuple[Decimal, Decimal]] = {}
    later = Decimal(1)  # bonus issues declared for later years
    for year in sorted(distributions, key=lambda d: d.fiscal_year, reverse=True):
        own = 1 + year.bonus_percent / _HUNDRED
        factors[year.fiscal_year] = (later * own, later)
        later *= own
    return factors


def analyse(
    *,
    dividends: Sequence[DatedDividend],
    distributions: Sequence[YearDistributions],
    facts: FactSet,
    face_value: Decimal,
    year_end_month: int,
    price: Decimal | None,
) -> DividendAnalysis:
    """Every covered fiscal year, the year in progress, and a summary."""
    ordered = sorted(dividends, key=lambda d: (d.ex_date, str(d.event_id)))
    covered = sorted(distributions, key=lambda d: d.fiscal_year)
    factors = _bonus_factors(covered)
    rights = sorted(d.fiscal_year for d in covered if d.right_percent)

    years: list[YearAnalysis] = []
    position = 0
    anchored = False
    for distribution in covered:
        year = fiscal_year(distribution.fiscal_year, year_end_month)
        total = _divide(distribution.cash_dividend_percent * face_value, _HUNDRED)
        runs = _runs(ordered, position, year, total, anchored=anchored)
        with_final = [r for r in runs if r[1] > r[0] and ordered[r[1] - 1].ex_date > year.end]
        if len(runs) > 1 and len(with_final) == 1:
            runs = with_final
        reasons: list[str] = []
        # A right issue, like a bonus issue, changes the share count after the year's dividends.
        right_years = [r for r in rights if r >= distribution.fiscal_year]
        if right_years:
            reasons.append(
                "per-share figures are not adjusted for the right issue declared for "
                + ", ".join(f"FY{r}" for r in right_years)
            )
        if len(runs) != 1:
            found = ", ".join(
                f"{d.ex_date.isoformat()} {d.dividend_per_share}"
                for d in ordered[position:]
                if year.start <= d.ex_date <= _month_end_after(year.end, FINAL_DIVIDEND_MONTHS)
            )
            reasons.insert(
                0,
                (
                    f"several runs of dividends add up to the source's {total} for {year.label}"
                    if runs
                    else f"no run of dividends adds up to the source's {total} for {year.label}"
                )
                + f" (dividends going ex in its window: {found or 'none'})",
            )
            years.append(
                _year(
                    year,
                    attribution=Attribution.UNMATCHED,
                    found=(),
                    distribution=distribution,
                    total=total,
                    factors=factors[distribution.fiscal_year],
                    facts=facts,
                    reasons=reasons,
                )
            )
            anchored = False
            continue
        start, stop = runs[0]
        years.append(
            _year(
                year,
                attribution=Attribution.MATCHED,
                found=tuple(ordered[start:stop]),
                distribution=distribution,
                total=total,
                factors=factors[distribution.fiscal_year],
                facts=facts,
                reasons=reasons,
            )
        )
        position, anchored = stop, True

    if covered and anchored:
        current = fiscal_year(covered[-1].fiscal_year + 1, year_end_month)
        so_far = tuple(d for d in ordered[position:] if d.ex_date >= current.start)
        years.append(
            _year(
                current,
                attribution=Attribution.UNCONFIRMED,
                found=so_far,
                distribution=None,
                total=None,
                factors=None,
                facts=facts,
                reasons=[],
            )
        )

    return DividendAnalysis(tuple(years), _summary(years, len(covered), price))


def _year(
    year: FiscalYear,
    *,
    attribution: Attribution,
    found: tuple[DatedDividend, ...],
    distribution: YearDistributions | None,
    total: Decimal | None,
    factors: tuple[Decimal, Decimal] | None,
    facts: FactSet,
    reasons: list[str],
) -> YearAnalysis:
    dividend_factor, eps_factor = factors or (Decimal(1), Decimal(1))
    declared = (
        None
        if attribution is Attribution.UNMATCHED
        else sum((d.dividend_per_share for d in found), Decimal(0))
    )
    eps: InputUsed | None = None
    eps_adjusted = payout = cover = None
    if attribution is Attribution.MATCHED:
        try:
            eps = resolve_eps(facts, year.period)
        except UnresolvedInput as exc:
            reasons.append(f"no payout or cover: {exc.message}")
        if eps is not None:
            eps_adjusted = _restated(eps.value, eps_factor)
            # Unrounded ratios of the restated figures (a bonus divides both alike).
            adjusted_dps = _divide(declared or Decimal(0), dividend_factor)
            adjusted_eps = _divide(eps.value, eps_factor)
            if eps.value <= 0:
                reasons.append(f"EPS is {eps.value}; payout and cover are not meaningful")
            else:
                payout = _quantize(_divide(adjusted_dps, adjusted_eps))
                if adjusted_dps > 0:
                    cover = _quantize(_divide(adjusted_eps, adjusted_dps))
                else:
                    reasons.append("no dividend for the year: cover is not meaningful")
    return YearAnalysis(
        year=year,
        attribution=attribution,
        dividends=found,
        dividend_per_share=declared,
        source_total_per_share=total,
        bonus_percent=distribution.bonus_percent if distribution else None,
        right_percent=distribution.right_percent if distribution else None,
        adjustment_factor=dividend_factor,
        dividend_per_share_adjusted=None
        if declared is None
        else _restated(declared, dividend_factor),
        eps=eps,
        eps_adjusted=eps_adjusted,
        payout_ratio=payout,
        dividend_cover=cover,
        reasons=tuple(reasons),
        distribution_observation_ids=distribution.observation_ids if distribution else (),
    )


def _summary(years: list[YearAnalysis], covered: int, price: Decimal | None) -> Summary:
    complete = [y for y in years if y.attribution is not Attribution.UNCONFIRMED]
    matched = [y for y in complete if y.attribution is Attribution.MATCHED]
    latest = complete[-1] if complete else None

    dividend_yield = None
    if latest is None:
        yield_reason: str | None = "the source covers no fiscal year"
    elif latest.dividend_per_share_adjusted is None:
        yield_reason = f"{latest.year.label}'s dividends could not be matched to the source"
    elif price is None:
        yield_reason = "no final share price is stored"
    else:
        dividend_yield = _quantize(_divide(latest.dividend_per_share_adjusted, price))
        yield_reason = None

    consecutive = 0
    for year in reversed(complete):
        if year.attribution is not Attribution.MATCHED or not year.dividend_per_share:
            break
        consecutive += 1
    cuts = sum(
        1
        for earlier, later in itertools.pairwise(matched)
        if (later.dividend_per_share_adjusted or 0) < (earlier.dividend_per_share_adjusted or 0)
    )

    growth = growth_reason = None
    first, last = (matched[0], matched[-1]) if matched else (None, None)
    if first is None or last is None or first is last:
        growth_reason = "needs two matched fiscal years"
    elif not first.dividend_per_share_adjusted or not last.dividend_per_share_adjusted:
        growth_reason = "no dividend in the first or last matched year"
    else:
        span = last.year.end.year - first.year.end.year
        ratio = _divide(last.dividend_per_share_adjusted, first.dividend_per_share_adjusted)
        with localcontext() as context:
            context.prec = 34
            growth = _quantize(ratio ** (Decimal(1) / Decimal(span)) - 1)

    return Summary(
        latest_fiscal_year=latest.year.label if latest and latest in matched else None,
        dividend_yield=dividend_yield,
        dividend_yield_reason=yield_reason,
        years_covered=covered,
        years_matched=len(matched),
        years_paid=sum(1 for y in matched if y.dividend_per_share),
        consecutive_years=consecutive,
        cuts=cuts,
        growth_rate=growth,
        growth_from=first.year.label if growth is not None and first else None,
        growth_to=last.year.label if growth is not None and last else None,
        growth_reason=growth_reason,
    )
