"""Quality checks on third-party dividend events (synthetic values)."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from finura.dividends.quality import DividendIssue, assess, is_year_only


@dataclass(frozen=True)
class Event:
    ex_date: date
    dividend_per_share: Decimal
    face_value: Decimal
    payout_percent: Decimal


def event(
    ex_date: date,
    dps: str,
    *,
    face_value: str = "10",
    payout: str | None = None,
) -> Event:
    """A dividend whose payout matches its face value unless ``payout`` says otherwise."""
    expected = Decimal(dps) * 100 / Decimal(face_value)
    return Event(
        ex_date, Decimal(dps), Decimal(face_value), Decimal(payout) if payout else expected
    )


def test_a_clean_history_has_no_issues() -> None:
    events = [event(date(2026, 3, 6), "8.5"), event(date(2026, 5, 11), "8.5")]
    assert assess(events) == [(), ()]


def test_first_january_is_a_year_only_placeholder() -> None:
    assert is_year_only(date(2015, 1, 1))
    assert not is_year_only(date(2015, 1, 2))
    assert assess([event(date(2019, 1, 1), "10.8")]) == [(DividendIssue.YEAR_ONLY_DATE,)]


def test_a_dividend_that_is_not_the_payout_of_face_value_is_flagged() -> None:
    events = [
        event(date(2026, 3, 6), "8.5", payout="85"),
        event(date(2026, 8, 10), "14.5", payout="140"),
        # A face value other than 10 is fine when the payout matches it.
        event(date(2026, 10, 1), "0.5", face_value="5", payout="10"),
    ]
    assert assess(events) == [(), (DividendIssue.PAYOUT_MISMATCH,), ()]


def test_the_later_of_two_equal_dividends_close_together_is_a_possible_duplicate() -> None:
    events = [
        event(date(2020, 12, 7), "2.55"),  # listed out of order on purpose
        event(date(2020, 12, 3), "2.55"),
        event(date(2020, 12, 22), "2.55"),  # 15 days after the last: a new event
        event(date(2020, 12, 10), "3.00"),  # close, but a different amount
    ]
    assert assess(events) == [(DividendIssue.POSSIBLE_DUPLICATE,), (), (), ()]


def test_year_only_placeholders_are_never_duplicates() -> None:
    events = [event(date(2019, 1, 1), "5"), event(date(2019, 1, 7), "5")]
    assert assess(events) == [(DividendIssue.YEAR_ONLY_DATE,), ()]
