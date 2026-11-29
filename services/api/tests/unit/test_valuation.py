"""Valuation multiples on in-memory inputs (synthetic values)."""

import uuid
from datetime import date
from decimal import Decimal

from finura.calculations.engine import FactSet, MetricStatus
from finura.financials.enums import PeriodType
from finura.valuation.engine import (
    DividendInput,
    PriceInput,
    ValuationResult,
    valuation_fingerprint,
    value,
)
from tests.unit.test_calculations import fact, vendor

PRICE = PriceInput(uuid.uuid4(), date(2026, 11, 13), Decimal("500"), "PKR", "prices")
FY2025 = (PeriodType.ANNUAL, date(2025, 1, 1), date(2025, 12, 31))
Q1_2026 = (PeriodType.QUARTER, date(2026, 1, 1), date(2026, 3, 31))
Q1_2025 = (PeriodType.QUARTER, date(2025, 1, 1), date(2025, 3, 31))
H1_2026 = (PeriodType.YEAR_TO_DATE, date(2026, 1, 1), date(2026, 6, 30))
H1_2025 = (PeriodType.YEAR_TO_DATE, date(2025, 1, 1), date(2025, 6, 30))
Q2_2026 = (PeriodType.QUARTER, date(2026, 4, 1), date(2026, 6, 30))
MAR_2026 = (PeriodType.INSTANT, None, date(2026, 3, 31))
JUN_2026 = (PeriodType.INSTANT, None, date(2026, 6, 30))
DEC_2026 = (PeriodType.INSTANT, None, date(2026, 12, 31))


def dividend(ex_date: date, dps: str) -> DividendInput:
    return DividendInput(uuid.uuid4(), ex_date, Decimal(dps), "market_db")


def run(
    *facts: object,
    third_party: tuple[object, ...] = (),
    dividends: tuple[DividendInput, ...] = (),
    face_value: Decimal | None = Decimal("10"),
    year_end_month: int = 12,
) -> dict[str, ValuationResult]:
    found = value(
        FactSet(facts, third_party),  # type: ignore[arg-type]
        price=PRICE,
        dividends=dividends,
        face_value=face_value,
        fiscal_year_end_month=year_end_month,
    )
    return {r.key: r for r in found}


def test_pe_on_the_last_fiscal_year() -> None:
    result = run(fact("eps_basic", "50", FY2025))["pe_last_fiscal_year"]
    assert (result.status, result.value, result.provisional) == (
        MetricStatus.COMPUTED,
        Decimal("10.0000000000"),
        False,
    )
    assert result.period == FY2025


def test_eps_basic_and_diluted_counts_as_eps() -> None:
    result = run(fact("eps_basic_and_diluted", "40", FY2025))["pe_last_fiscal_year"]
    assert result.value == Decimal("12.5000000000")


def test_trailing_eps_rolls_the_year_forward() -> None:
    found = run(
        fact("eps_basic_and_diluted", "13", Q1_2026),
        fact("eps_basic_and_diluted", "12", Q1_2025),
        fact("eps_basic", "49", FY2025),
    )
    result = found["pe_trailing"]
    (eps,) = result.inputs
    assert eps.value == Decimal(50)  # 13 + 49 - 12
    assert eps.period == (PeriodType.ANNUAL, date(2025, 4, 1), date(2026, 3, 31))
    assert result.value == Decimal("10.0000000000")
    assert len(eps.fact_ids) == 3


def test_trailing_eps_uses_the_longest_year_to_date_and_ignores_lone_quarters() -> None:
    found = run(
        fact("eps_basic", "24", H1_2026),
        fact("eps_basic", "26", H1_2025),
        fact("eps_basic", "52", FY2025),
        fact("eps_basic", "11", Q2_2026),  # not from the year start: never a base
    )
    assert found["pe_trailing"].inputs[0].value == Decimal(50)


def test_trailing_eps_without_the_comparative_is_blocked_with_the_reason() -> None:
    result = run(fact("eps_basic", "13", Q1_2026), fact("eps_basic", "49", FY2025))["pe_trailing"]
    assert result.status is MetricStatus.BLOCKED
    assert "the same months a year earlier" in (result.reason or "")
    assert "no verified eps_basic quarter 2025-01-01..2025-03-31" in (result.reason or "")


def test_trailing_eps_at_a_june_year_end_company() -> None:
    q1 = (PeriodType.QUARTER, date(2026, 7, 1), date(2026, 9, 30))
    q1_before = (PeriodType.QUARTER, date(2025, 7, 1), date(2025, 9, 30))
    fy = (PeriodType.ANNUAL, date(2025, 7, 1), date(2026, 6, 30))
    found = run(
        fact("eps_basic", "10", q1),
        fact("eps_basic", "8", q1_before),
        fact("eps_basic", "48", fy),
        year_end_month=6,
    )
    assert found["pe_trailing"].inputs[0].value == Decimal(50)


def test_a_loss_gives_no_pe() -> None:
    result = run(fact("eps_basic", "-5", FY2025))["pe_last_fiscal_year"]
    assert (result.status, result.reason_code) == (MetricStatus.BLOCKED, "negative_denominator")


def test_price_to_book_and_market_cap_from_share_capital_and_face_value() -> None:
    found = run(
        fact("total_equity", "2000", MAR_2026),
        fact("share_capital", "100", MAR_2026),  # 10 shares of 10
    )
    pb, cap = found["price_to_book"], found["market_capitalisation"]
    assert pb.value == Decimal("2.5000000000")  # 500 / (2000 / 10)
    assert cap.value == Decimal(5000)
    assert pb.period == cap.period == MAR_2026


def test_balance_inputs_come_from_the_latest_date_that_has_them_all() -> None:
    found = run(
        fact("total_equity", "2000", MAR_2026),
        fact("share_capital", "100", MAR_2026),
        third_party=(vendor("total_equity", "3000", JUN_2026),),  # no share capital then
    )
    pb = found["price_to_book"]
    assert (pb.period, pb.provisional) == (MAR_2026, False)


def test_balances_after_the_price_date_are_not_used() -> None:
    found = run(fact("total_equity", "2000", DEC_2026), fact("share_capital", "100", DEC_2026))
    assert found["price_to_book"].reason == (
        "no balance sheet with total_equity, share_capital before the price date"
    )


def test_without_a_face_value_shares_are_unknown() -> None:
    found = run(
        fact("total_equity", "2000", MAR_2026),
        fact("share_capital", "100", MAR_2026),
        face_value=None,
    )
    assert found["price_to_book"].reason == "the company's face value is not recorded"
    assert found["market_capitalisation"].status is MetricStatus.BLOCKED


def test_negative_equity_gives_no_price_to_book() -> None:
    found = run(fact("total_equity", "-1", MAR_2026), fact("share_capital", "100", MAR_2026))
    assert found["price_to_book"].reason_code == "negative_denominator"


def test_dividend_yield_counts_the_last_twelve_months_and_is_provisional() -> None:
    paid = (
        dividend(date(2025, 11, 13), "99"),  # exactly a year earlier: outside
        dividend(date(2025, 11, 14), "10"),
        dividend(date(2026, 11, 13), "15"),
        dividend(date(2026, 11, 14), "99"),  # after the price date
    )
    result = run(dividends=paid)["dividend_yield_trailing"]
    assert result.value == Decimal("0.0500000000")  # 25 / 500
    assert [d.ex_date for d in result.dividends] == [date(2025, 11, 14), date(2026, 11, 13)]
    assert result.provisional


def test_no_recent_dividend_blocks_the_yield() -> None:
    result = run(dividends=(dividend(date(2024, 1, 5), "10"),))["dividend_yield_trailing"]
    assert result.status is MetricStatus.BLOCKED


def test_a_third_party_eps_makes_the_pe_provisional() -> None:
    result = run(third_party=(vendor("eps_basic", "50", FY2025, precision="0.01"),))[
        "pe_last_fiscal_year"
    ]
    assert (result.value, result.provisional) == (Decimal("10.0000000000"), True)


def _ev_inputs(pbt: str = "300") -> tuple[object, ...]:
    return (
        fact("share_capital", "100", JUN_2026),  # 10 shares at face value 10
        fact("long_term_borrowings", "900", JUN_2026),
        fact("current_portion_of_long_term_borrowings", "100", JUN_2026),
        fact("short_term_borrowings", "0", JUN_2026),
        fact("cash_and_bank_balances", "400", JUN_2026),
        fact("profit_before_tax", pbt, FY2025),
        fact("finance_costs", "-60", FY2025),
    )


def test_ev_to_ebitda_on_the_last_fiscal_year_with_third_party_depreciation() -> None:
    found = run(
        *_ev_inputs(),
        third_party=(
            vendor("depreciation", "130", FY2025, precision="1"),
            vendor("amortisation", "10", FY2025, precision="1"),
        ),
    )
    result = found["ev_to_ebitda"]
    # EV = 500 * 10 + (900 + 100 + 0 - 400) = 5,600; EBITDA = 300 + 60 + 130 + 10 = 500
    assert (result.status, result.value, result.period) == (
        MetricStatus.COMPUTED,
        Decimal("11.2000000000"),
        FY2025,
    )
    assert result.provisional
    assert {i.concept for i in result.inputs} >= {"share_capital", "depreciation", "amortisation"}


def test_ev_to_ebitda_says_what_is_missing() -> None:
    result = run(*_ev_inputs())["ev_to_ebitda"]
    assert (result.status, result.reason_code) == (MetricStatus.BLOCKED, "missing_input")
    assert "depreciation" in (result.reason or "")


def test_ev_to_ebitda_uses_only_the_last_fiscal_year() -> None:
    fy2024 = (PeriodType.ANNUAL, date(2024, 1, 1), date(2024, 12, 31))
    found = run(
        *_ev_inputs(),  # FY2025, without depreciation
        fact("profit_before_tax", "300", fy2024),
        fact("finance_costs", "-60", fy2024),
        fact("depreciation", "130", fy2024),
        fact("amortisation", "10", fy2024),
    )
    result = found["ev_to_ebitda"]
    assert result.status is MetricStatus.BLOCKED
    assert (result.reason or "").startswith("the last fiscal year, to 2025-12-31:")


def test_ev_to_ebitda_is_not_meaningful_on_negative_ebitda() -> None:
    found = run(
        *_ev_inputs(pbt="-500"),
        fact("depreciation", "10", FY2025),
        fact("amortisation", "0", FY2025),
    )
    assert found["ev_to_ebitda"].reason_code == "negative_denominator"


def test_fingerprint_changes_with_the_price_and_dividends() -> None:
    facts = FactSet([fact("eps_basic", "50", FY2025)])
    base = valuation_fingerprint(facts, price=PRICE, dividends=(), face_value=Decimal(10))
    moved = PriceInput(PRICE.price_id, PRICE.trade_date, Decimal("501"), "PKR", "prices")
    assert valuation_fingerprint(facts, price=moved, dividends=(), face_value=Decimal(10)) != base
    paid = (dividend(date(2026, 3, 1), "5"),)
    assert valuation_fingerprint(facts, price=PRICE, dividends=paid, face_value=Decimal(10)) != base
