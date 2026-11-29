"""Checks on third-party dividend events, worked out whenever they are read."""

from collections.abc import Sequence
from datetime import date, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import Protocol


class DividendIssue(StrEnum):
    YEAR_ONLY_DATE = "year_only_date"
    """The ex-date is 1 January, a PSX holiday: the source's placeholder for a
    year whose real ex-dates it does not have. The figure may be a whole year's."""
    PAYOUT_MISMATCH = "payout_mismatch"
    """The dividend per share is not the payout percentage of the face value."""
    POSSIBLE_DUPLICATE = "possible_duplicate"
    """An earlier event has the same dividend per share within ``DUPLICATE_WINDOW``."""


UNUSABLE_FOR_CALCULATION = frozenset(
    {DividendIssue.YEAR_ONLY_DATE, DividendIssue.POSSIBLE_DUPLICATE}
)
"""Issues that keep an event out of every calculation: no real ex-date, or likely listed twice."""

DUPLICATE_WINDOW = timedelta(days=14)
# The source stores dividends per share to four decimals.
_DPS_TOLERANCE = Decimal("0.0001")


class ReportedDividend(Protocol):
    @property
    def ex_date(self) -> date: ...
    @property
    def dividend_per_share(self) -> Decimal: ...
    @property
    def face_value(self) -> Decimal: ...
    @property
    def payout_percent(self) -> Decimal: ...


def is_year_only(ex_date: date) -> bool:
    return (ex_date.month, ex_date.day) == (1, 1)


def assess(events: Sequence[ReportedDividend]) -> list[tuple[DividendIssue, ...]]:
    """The issues of each of one company's events, in the order given."""
    dated = sorted(
        (i for i, event in enumerate(events) if not is_year_only(event.ex_date)),
        key=lambda i: events[i].ex_date,
    )
    duplicates: set[int] = set()
    for position, i in enumerate(dated):
        for j in dated[:position]:
            earlier, later = events[j], events[i]
            if (
                later.ex_date - earlier.ex_date <= DUPLICATE_WINDOW
                and earlier.dividend_per_share == later.dividend_per_share
            ):
                duplicates.add(i)
    issues: list[tuple[DividendIssue, ...]] = []
    for i, event in enumerate(events):
        found: list[DividendIssue] = []
        if is_year_only(event.ex_date):
            found.append(DividendIssue.YEAR_ONLY_DATE)
        expected = event.face_value * event.payout_percent / 100
        if abs(expected - event.dividend_per_share) > _DPS_TOLERANCE:
            found.append(DividendIssue.PAYOUT_MISMATCH)
        if i in duplicates:
            found.append(DividendIssue.POSSIBLE_DUPLICATE)
        issues.append(tuple(found))
    return issues
