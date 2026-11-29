"""Dividend analysis on in-memory inputs (synthetic values)."""

import uuid
from datetime import date
from decimal import Decimal

from finura.calculations.engine import FactSet
from finura.dividends.analysis import (
    Attribution,
    DatedDividend,
    DividendAnalysis,
    YearDistributions,
    analyse,
    fiscal_year,
)
from tests.unit.test_calculations import fact, vendor


def paid(day: str, dps: str) -> DatedDividend:
    return DatedDividend(uuid.uuid4(), date.fromisoformat(day), Decimal(dps))


def declared(year: int, dividend: str, bonus: str = "0", right: str = "0") -> YearDistributions:
    """Percentages of a face value of 10: "150" is PKR 15 a share."""
    return YearDistributions(year, Decimal(dividend), Decimal(bonus), Decimal(right), ())


def eps(year: int, value: str, *, year_end_month: int = 12) -> object:
    return fact("eps_basic", value, fiscal_year(year, year_end_month).period)


def run(
    dividends: list[DatedDividend],
    distributions: list[YearDistributions],
    *facts: object,
    third_party: tuple[object, ...] = (),
    price: str | None = "200",
    year_end_month: int = 12,
) -> DividendAnalysis:
    return analyse(
        dividends=dividends,
        distributions=distributions,
        facts=FactSet(facts, third_party),  # type: ignore[arg-type]
        face_value=Decimal(10),
        year_end_month=year_end_month,
        price=Decimal(price) if price else None,
    )


# A December year end: interims in May, Aug and Nov, the final in March after the year.
DIVIDENDS = [
    paid("2024-03-20", "6"),  # FY2023's final: before the covered years
    paid("2024-05-08", "2"),
    paid("2024-08-08", "3"),
    paid("2024-11-03", "4"),
    paid("2025-03-20", "6"),  # FY2024's final
    paid("2025-05-08", "3"),
    paid("2025-08-08", "3"),
    paid("2025-11-03", "4"),
    paid("2026-03-06", "8"),  # FY2025's final
    paid("2026-05-11", "5"),  # FY2026's first interim
]


def test_dividends_are_matched_to_the_year_they_were_declared_for() -> None:
    result = run(DIVIDENDS, [declared(2024, "150"), declared(2025, "180")])

    fy2024, fy2025, fy2026 = result.years
    assert (fy2024.year.label, fy2024.attribution) == ("FY2024", Attribution.MATCHED)
    assert [d.ex_date for d in fy2024.dividends] == [
        date(2024, 5, 8),
        date(2024, 8, 8),
        date(2024, 11, 3),
        date(2025, 3, 20),
    ]
    assert (fy2024.dividend_per_share, fy2024.source_total_per_share) == (Decimal(15), Decimal(15))
    assert fy2025.dividend_per_share == Decimal(18)
    # After the last covered year: shown, but not checked against a total.
    assert (fy2026.year.label, fy2026.attribution) == ("FY2026", Attribution.UNCONFIRMED)
    assert fy2026.dividend_per_share == Decimal(5)
    assert fy2026.payout_ratio is None


def test_payout_and_cover_against_annual_eps() -> None:
    result = run(
        DIVIDENDS,
        [declared(2024, "150")],
        eps(2024, "30"),
    )
    year = result.years[0]
    assert (year.payout_ratio, year.dividend_cover) == (
        Decimal("0.5000000000"),
        Decimal("2.0000000000"),
    )
    assert year.eps is not None
    assert not year.eps.third_party


def test_a_bonus_issue_restates_earlier_years_to_todays_share_count() -> None:
    # A 100% bonus declared for FY2025: FY2024's and FY2025's dividends were paid
    # on the old count, FY2025's EPS is already on the new one.
    result = run(
        DIVIDENDS,
        [declared(2024, "150"), declared(2025, "180", bonus="100")],
        eps(2024, "30"),
        eps(2025, "18"),
    )
    fy2024, fy2025, _ = result.years
    assert (fy2024.adjustment_factor, fy2024.dividend_per_share_adjusted) == (
        Decimal(2),
        Decimal("7.5000000000"),
    )
    assert fy2024.eps_adjusted == Decimal("15.0000000000")
    assert fy2024.payout_ratio == Decimal("0.5000000000")  # unchanged by the bonus
    assert fy2025.dividend_per_share_adjusted == Decimal("9.0000000000")
    assert fy2025.eps_adjusted == Decimal(18)
    assert fy2025.payout_ratio == Decimal("0.5000000000")  # 18 on the old count over 36


def test_a_year_that_does_not_add_up_is_unmatched_and_the_next_still_matches() -> None:
    result = run(DIVIDENDS, [declared(2024, "151"), declared(2025, "180")], eps(2024, "30"))
    fy2024, fy2025, _ = result.years
    assert fy2024.attribution is Attribution.UNMATCHED
    assert fy2024.dividend_per_share is None
    assert fy2024.payout_ratio is None
    assert "no run of dividends adds up to the source's 15.1 for FY2024" in fy2024.reasons[0]
    assert (fy2025.attribution, fy2025.dividend_per_share) == (Attribution.MATCHED, Decimal(18))
    assert result.summary.consecutive_years == 1


def test_a_total_more_than_one_run_adds_up_to_is_unmatched() -> None:
    dividends = [paid("2024-05-08", "5"), paid("2024-08-08", "5"), paid("2024-11-03", "5")]
    result = run(dividends, [declared(2024, "100")])
    assert result.years[0].attribution is Attribution.UNMATCHED
    assert result.years[0].reasons[0].startswith("several runs")


def test_a_year_without_a_dividend_breaks_the_streak() -> None:
    dividends = [paid("2024-05-08", "5"), paid("2026-05-08", "6")]
    result = run(
        dividends, [declared(2024, "50"), declared(2025, "0"), declared(2026, "60")], eps(2025, "9")
    )
    _, fy2025, fy2026 = result.years[:3]
    assert (fy2025.attribution, fy2025.dividend_per_share, fy2025.dividends) == (
        Attribution.MATCHED,
        Decimal(0),
        (),
    )
    assert fy2025.payout_ratio == 0
    assert fy2025.dividend_cover is None
    assert fy2026.dividend_per_share == Decimal(6)
    assert (result.summary.years_paid, result.summary.consecutive_years) == (2, 1)


def test_a_right_issue_is_a_warning_on_the_years_before_it() -> None:
    result = run(DIVIDENDS, [declared(2024, "150"), declared(2025, "180", right="20")])
    fy2024, fy2025, _ = result.years
    assert any("right issue declared for FY2025" in r for r in fy2024.reasons)
    assert any("right issue" in r for r in fy2025.reasons)
    assert fy2024.adjustment_factor == 1


def test_losses_give_no_payout() -> None:
    result = run(DIVIDENDS, [declared(2024, "150")], eps(2024, "-3"))
    year = result.years[0]
    assert (year.payout_ratio, year.dividend_cover) == (None, None)
    assert "not meaningful" in year.reasons[-1]


def test_third_party_eps_is_used_and_marked() -> None:
    period = fiscal_year(2024, 12).period
    result = run(
        DIVIDENDS,
        [declared(2024, "150")],
        third_party=(vendor("eps_basic", "30", period, precision="0.01"),),
    )
    year = result.years[0]
    assert year.eps is not None
    assert year.eps.third_party
    assert year.payout_ratio == Decimal("0.5000000000")


def test_summary_yield_growth_and_cuts() -> None:
    dividends = [
        paid("2022-05-08", "10"),
        paid("2023-05-08", "8"),
        paid("2024-05-08", "12"),
        paid("2025-05-08", "20"),
    ]
    distributions = [
        declared(2022, "100"),
        declared(2023, "80"),
        declared(2024, "120"),
        declared(2025, "200"),
    ]
    summary = run(dividends, distributions, price="400").summary

    assert summary.latest_fiscal_year == "FY2025"
    assert summary.dividend_yield == Decimal("0.0500000000")  # 20 / 400
    assert (summary.years_covered, summary.years_matched, summary.years_paid) == (4, 4, 4)
    assert (summary.consecutive_years, summary.cuts) == (4, 1)
    # (20 / 10) ** (1 / 3) - 1
    assert summary.growth_rate == Decimal("0.2599210499")
    assert (summary.growth_from, summary.growth_to) == ("FY2022", "FY2025")


def test_summary_explains_what_it_cannot_work_out() -> None:
    summary = run(DIVIDENDS, [declared(2024, "151")], price=None).summary
    assert summary.latest_fiscal_year is None
    assert summary.dividend_yield_reason == "FY2024's dividends could not be matched to the source"
    assert summary.growth_reason == "needs two matched fiscal years"

    no_price = run(DIVIDENDS, [declared(2024, "150")], price=None).summary
    assert no_price.dividend_yield_reason == "no final share price is stored"
    assert run([], []).summary.dividend_yield_reason == "the source covers no fiscal year"


def test_a_june_year_end() -> None:
    dividends = [paid("2025-02-10", "4"), paid("2025-09-20", "6")]  # FY2025: interim, final
    result = run(dividends, [declared(2025, "100")], year_end_month=6)
    year = result.years[0]
    assert (year.year.start, year.year.end) == (date(2024, 7, 1), date(2025, 6, 30))
    assert (year.attribution, year.dividend_per_share) == (Attribution.MATCHED, Decimal(10))


def test_the_next_years_first_interim_is_never_counted_with_this_years_final() -> None:
    # FY2025 (June): interims 2.0 and 1.0, final 2.5 in October; 2.0 in November is
    # FY2026's first interim. A total of 7.5 is only reachable by taking it.
    dividends = [
        paid("2024-11-08", "2"),
        paid("2025-05-09", "1"),
        paid("2025-10-17", "2.5"),
        paid("2025-11-10", "2"),
    ]
    year = run(dividends, [declared(2025, "75")], year_end_month=6).years[0]
    assert year.attribution is Attribution.UNMATCHED


def test_a_final_and_a_special_dividend_on_the_same_ex_date_both_count() -> None:
    dividends = [paid("2025-05-09", "1"), paid("2025-10-17", "2.5"), paid("2025-10-17", "1")]
    year = run(dividends, [declared(2025, "45")], year_end_month=6).years[0]
    assert (year.attribution, year.dividend_per_share) == (Attribution.MATCHED, Decimal("4.5"))


def test_the_window_runs_to_the_month_end_six_months_after_the_year() -> None:
    dividends = [paid("2025-05-09", "1"), paid("2025-12-31", "2")]  # June year end
    year = run(dividends, [declared(2025, "30")], year_end_month=6).years[0]
    assert (year.attribution, len(year.dividends)) == (Attribution.MATCHED, 2)
