"""Fiscal periods as analysts read them: "FY2026", "FY2026 Q1", "FY2026 9M".

A fiscal year is labelled by the calendar year in which it ends (OGDC's FY2026
runs from July 2025 to June 2026), as PSX and the third-party sources do.
"""

from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from finura.financials.enums import PeriodType


class Frequency(StrEnum):
    ANNUAL = "annual"
    QUARTERLY = "quarterly"


def _months_after_year_end(end: date, year_end_month: int) -> int:
    """0 at the fiscal year end, 3 at the end of Q1, and so on."""
    return (end.month - year_end_month) % 12


def fiscal_year(end: date, year_end_month: int) -> int:
    return end.year if end.month <= year_end_month else end.year + 1


def fiscal_label(
    period_type: PeriodType, start: date | None, end: date, year_end_month: int
) -> str:
    """The period's fiscal name; the end date when it does not close a fiscal quarter."""
    months_after = _months_after_year_end(end, year_end_month)
    if months_after % 3:
        return end.isoformat()
    year = f"FY{fiscal_year(end, year_end_month)}"
    if period_type is PeriodType.ANNUAL or (period_type is PeriodType.INSTANT and not months_after):
        return year
    if period_type is PeriodType.YEAR_TO_DATE and start is not None:
        months = (end.year - start.year) * 12 + end.month - start.month + 1
        return f"{year} {months}M"
    return f"{year} Q{months_after // 3 or 4}"


@dataclass(frozen=True)
class Column:
    """A period shown as a table column, with its fiscal name."""

    label: str
    period_type: PeriodType
    period_start: date | None
    period_end: date


def column(period_type: PeriodType, start: date | None, end: date, year_end_month: int) -> Column:
    return Column(fiscal_label(period_type, start, end, year_end_month), period_type, start, end)


def in_frequency(
    period_type: PeriodType,
    end: date,
    frequency: Frequency,
    year_end_month: int,
    *,
    cumulative: bool = False,
) -> bool:
    """Whether a period belongs in an annual or a quarterly view.

    Annual views show fiscal years and year-end balances. Quarterly views show
    discrete quarters and quarter-end balances; ``cumulative`` views (cash
    flows, which Pakistani companies report year to date) show every interim
    period and the full year instead.
    """
    months_after = _months_after_year_end(end, year_end_month)
    if period_type is PeriodType.INSTANT:
        return not months_after if frequency is Frequency.ANNUAL else not months_after % 3
    if frequency is Frequency.ANNUAL:
        return period_type is PeriodType.ANNUAL
    if cumulative:
        return True
    return period_type is PeriodType.QUARTER
