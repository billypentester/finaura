"""Turning a source's fiscal labels ("FY2026 Q1") into dated periods.

A fiscal year is labelled by the calendar year in which it ends (OGDC's
FY2026 runs from July 2025 to June 2026), as PSX and the sources do.
"""

import calendar
from dataclasses import dataclass
from datetime import date, timedelta

from finura.financials.enums import PeriodType

QUARTERS = {"Q1": 1, "Q2": 2, "Q3": 3, "Q4": 4}


@dataclass(frozen=True)
class Period:
    period_type: PeriodType
    start: date | None
    end: date


def _month_end(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


def _shift_months(year: int, month: int, months: int) -> tuple[int, int]:
    index = year * 12 + (month - 1) + months
    return index // 12, index % 12 + 1


def _period_end(fiscal_year: int, fiscal_period: str, year_end_month: int) -> date:
    quarter = 4 if fiscal_period == "FY" else QUARTERS[fiscal_period]
    year, month = _shift_months(fiscal_year, year_end_month, -3 * (4 - quarter))
    return _month_end(year, month)


def _start_after(end: date, months: int) -> date:
    year, month = _shift_months(end.year, end.month, -months)
    return _month_end(year, month) + timedelta(days=1)


def duration(fiscal_year: int, fiscal_period: str, year_end_month: int) -> Period:
    """A discrete quarter ("Q1"…"Q4") or a whole fiscal year ("FY")."""
    end = _period_end(fiscal_year, fiscal_period, year_end_month)
    if fiscal_period == "FY":
        return Period(PeriodType.ANNUAL, _start_after(end, 12), end)
    return Period(PeriodType.QUARTER, _start_after(end, 3), end)


def instant(fiscal_year: int, fiscal_period: str, year_end_month: int) -> Period:
    """The balance-sheet date closing that quarter or year."""
    return Period(PeriodType.INSTANT, None, _period_end(fiscal_year, fiscal_period, year_end_month))
