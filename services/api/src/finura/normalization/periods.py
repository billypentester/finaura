"""Reporting periods from printed column headings.

A duration column must state both its length ("Quarter ended", "Nine months
ended") and its end date; the start date is then fixed by the stated length.
A heading that lacks either, or states more than one, is ambiguous and is
reported rather than guessed.
"""

import calendar
import re
from dataclasses import dataclass
from datetime import date, timedelta

from finura.financials.enums import PeriodType, StatementType

_MONTHS = {
    name.lower(): number
    for number in range(1, 13)
    for name in (calendar.month_name[number], calendar.month_abbr[number])
}
_MONTH = "|".join(sorted(_MONTHS, key=len, reverse=True))
# OCR sometimes drops the space between month and day ("September30, 2026").
_MONTH_DAY_YEAR = re.compile(rf"\b({_MONTH})\.?\s*(\d{{1,2}}),?\s+((?:19|20)\d{{2}})\b", re.I)
_DAY_MONTH_YEAR = re.compile(rf"\b(\d{{1,2}})\s+({_MONTH})\.?,?\s+((?:19|20)\d{{2}})\b", re.I)
# "30.09.2026", "30-06-2026": Pakistani filings print numeric dates day first.
_YEAR = re.compile(r"\b((?:19|20)\d{2})\b")
_NUMERIC_DATE = re.compile(r"\b(\d{1,2})([.-])(\d{1,2})\2((?:19|20)\d{2})\b")

# "three months", "three month period", "three-month", "3 months".
_DURATIONS: tuple[tuple[re.Pattern[str], int], ...] = (
    (re.compile(r"\b(?:quarter|(?:three|3)[- ]months?)\b", re.I), 3),
    (re.compile(r"\b(?:half[- ]year|(?:six|6)[- ]months?)\b", re.I), 6),
    (re.compile(r"\b(?:nine|9)[- ]months?\b", re.I), 9),
    (
        re.compile(r"(?<!half )(?<!half-)\byear ended\b|\b(?:twelve|12)[- ]months?\b", re.I),
        12,
    ),
)
_INSTANT_STATEMENTS = frozenset({StatementType.FINANCIAL_POSITION})


class AmbiguousPeriodError(ValueError):
    pass


@dataclass(frozen=True)
class ColumnPeriod:
    period_type: PeriodType
    start: date | None
    end: date
    months: int | None
    length_from_title: bool = False
    """The column heading gave only a date; the length is the one the title states."""
    date_from_title: bool = False
    """The column heading gave only a year; the month and day are the title's."""


def _dates(text: str) -> set[date]:
    found: set[date] = set()
    for month, day, year in _MONTH_DAY_YEAR.findall(text):
        found.add(_make_date(int(year), _MONTHS[month.lower()], int(day)))
    for day, month, year in _DAY_MONTH_YEAR.findall(text):
        found.add(_make_date(int(year), _MONTHS[month.lower()], int(day)))
    for day, _, month, year in _NUMERIC_DATE.findall(text):
        found.add(_make_date(int(year), int(month), int(day)))
    return found


def _make_date(year: int, month: int, day: int) -> date:
    try:
        return date(year, month, day)
    except ValueError as exc:
        raise AmbiguousPeriodError(f"'{day} {month} {year}' is not a valid date") from exc


def months_before(end: date, months: int) -> date:
    """First day of a period of ``months`` whole months ending on ``end``."""
    following = end + timedelta(days=1)
    month_index = following.year * 12 + (following.month - 1) - months
    year, month = divmod(month_index, 12)
    day = min(following.day, calendar.monthrange(year, month + 1)[1])
    return date(year, month + 1, day)


def _durations(text: str) -> set[int]:
    return {months for pattern, months in _DURATIONS if pattern.search(text)}


def _title_length(title: str | None, end: date) -> int | None:
    """Length stated by a title like "for the three month period ended March 31, 2026".

    Applies only when the title states exactly one length and one date whose
    month and day match the column (the comparative column is the same period
    of the prior year).
    """
    if not title:
        return None
    lengths, dates = _durations(title), _dates(title)
    if len(lengths) != 1 or len(dates) != 1:
        return None
    title_end = next(iter(dates))
    if (title_end.month, title_end.day) != (end.month, end.day):
        return None
    return next(iter(lengths))


def _date_from_title(header: str, title: str | None) -> date | None:
    """A column headed only by a year ("2026") under a title stating one date
    ("for the year ended June 30, 2026"): that day and month in the column's year."""
    if not title:
        return None
    years, dates = set(_YEAR.findall(header)), _dates(title)
    if len(years) != 1 or len(dates) != 1:
        return None
    stated = next(iter(dates))
    return _make_date(int(years.pop()), stated.month, stated.day)


def parse_column_period(
    header: str, statement_type: StatementType, *, title: str | None = None
) -> ColumnPeriod:
    if not header.strip():
        raise AmbiguousPeriodError("the value is not under any column heading")
    dates = _dates(header)
    date_from_title = False
    if not dates:
        from_title_date = _date_from_title(header, title)
        if from_title_date is None:
            raise AmbiguousPeriodError(f"no date found in column heading '{header}'")
        dates, date_from_title = {from_title_date}, True
    if len(dates) > 1:
        raise AmbiguousPeriodError(f"more than one date in column heading '{header}'")
    end = dates.pop()
    durations = _durations(header)

    if statement_type in _INSTANT_STATEMENTS:
        if durations:
            raise AmbiguousPeriodError(
                f"balance-sheet column heading '{header}' describes a duration"
            )
        return ColumnPeriod(PeriodType.INSTANT, None, end, None, date_from_title=date_from_title)

    from_title = False
    if not durations:
        title_length = _title_length(title, end)
        if title_length is None:
            raise AmbiguousPeriodError(f"column heading '{header}' does not state a period length")
        durations, from_title = {title_length}, True
    if len(durations) > 1:
        raise AmbiguousPeriodError(f"column heading '{header}' states several period lengths")
    months = durations.pop()
    period_type = {3: PeriodType.QUARTER, 12: PeriodType.ANNUAL}.get(
        months, PeriodType.YEAR_TO_DATE
    )
    return ColumnPeriod(
        period_type, months_before(end, months), end, months, from_title, date_from_title
    )
