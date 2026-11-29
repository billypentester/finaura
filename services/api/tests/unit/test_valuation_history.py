"""Valuation at past fiscal year ends, on in-memory inputs (synthetic values)."""

import uuid
from datetime import date, timedelta
from decimal import Decimal

from finura.calculations.engine import FactSet, MetricStatus
from finura.financials.enums import PeriodType
from finura.valuation.engine import PriceInput
from finura.valuation.history import valuation_history
from tests.unit.test_calculations import fact, vendor


def close(day: date, price: str) -> PriceInput:
    return PriceInput(uuid.uuid4(), day, Decimal(price), "PKR", "prices")


def year(end_year: int) -> tuple[PeriodType, date, date]:
    return (PeriodType.ANNUAL, date(end_year, 1, 1), date(end_year, 12, 31))


def instant(day: date) -> tuple[PeriodType, None, date]:
    return (PeriodType.INSTANT, None, day)


def test_each_year_end_is_valued_with_that_years_own_inputs() -> None:
    dec_2025 = date(2025, 12, 31)
    facts = FactSet(
        (
            fact("eps_basic", "50", year(2025)),
            fact("total_equity", "2000", instant(dec_2025)),
            fact("share_capital", "100", instant(dec_2025)),
        ),
        (vendor("eps_basic", "20", year(2024), precision="0.01"),),
    )
    prices = [
        close(date(2024, 12, 27), "200"),  # the last close of 2024 (31 Dec was a holiday)
        close(date(2025, 12, 31), "600"),
        close(date(2026, 11, 13), "700"),  # today's, never a year end's
    ]
    found = valuation_history(
        facts,
        prices=prices,
        dividends=(),
        face_value=Decimal(10),
        fiscal_year_end_month=12,
        before=date(2026, 11, 13),
    )

    fy2025, fy2024 = found
    assert (fy2025.year.label, fy2025.price.price) == ("FY2025", Decimal(600))
    pe, pb, dividend_yield = fy2025.results
    assert (pe.key, pe.value, pe.provisional) == ("pe_last_fiscal_year", Decimal(12), False)
    assert (pb.key, pb.value) == ("price_to_book", Decimal(3))  # 600 / (2000 x 10 / 100)
    assert dividend_yield.status is MetricStatus.BLOCKED  # no dividends in the year

    assert (fy2024.year.label, fy2024.price.trade_date) == ("FY2024", date(2024, 12, 27))
    pe, pb, _ = fy2024.results
    # Valued as at 31 Dec 2024 with the 27 Dec close: 2024's own (third-party) EPS.
    assert (pe.value, pe.provisional, pe.period) == (Decimal(10), True, year(2024))
    assert pb.status is MetricStatus.BLOCKED  # 2024's balance sheet is not on file
    assert pb.reason is not None


def test_years_without_a_close_near_their_end_are_left_out() -> None:
    facts = FactSet((fact("eps_basic", "50", year(2025)),), ())
    prices = [
        close(date(2025, 12, 31) - timedelta(days=11), "600"),  # too long before the year end
        close(date(2026, 6, 30), "700"),
    ]
    found = valuation_history(
        facts,
        prices=prices,
        dividends=(),
        face_value=Decimal(10),
        fiscal_year_end_month=12,
        before=date(2026, 6, 30),
    )
    assert found == []


def test_a_june_year_end_starts_from_the_last_completed_year() -> None:
    facts = FactSet(
        (fact("eps_basic", "25", (PeriodType.ANNUAL, date(2025, 7, 1), date(2026, 6, 30))),), ()
    )
    prices = [close(date(2026, 6, 30), "250"), close(date(2026, 11, 13), "300")]
    found = valuation_history(
        facts,
        prices=prices,
        dividends=(),
        face_value=Decimal(10),
        fiscal_year_end_month=6,
        before=date(2026, 11, 13),
        years=2,
    )
    ((fy2026),) = found
    assert fy2026.year.label == "FY2026"
    assert fy2026.results[0].value == Decimal(10)
