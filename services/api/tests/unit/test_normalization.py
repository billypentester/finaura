from datetime import date
from decimal import Decimal

import pytest

from finura.financials.enums import FactUnit, PeriodType, StatementType
from finura.normalization.numbers import NumberFormatError, parse_reported_number
from finura.normalization.periods import (
    AmbiguousPeriodError,
    months_before,
    parse_column_period,
)
from finura.normalization.taxonomy import CONCEPTS, lookup, normalize_label, requires_negative
from finura.normalization.units import parse_unit_declaration, row_currency_marker

PL = StatementType.PROFIT_OR_LOSS
FP = StatementType.FINANCIAL_POSITION
CF = StatementType.CASH_FLOWS


# --- numbers ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1,234,567", Decimal(1234567)),
        ("(1,234)", Decimal(-1234)),
        ("-1,234", Decimal(-1234)),
        ("802", Decimal(802)),
        ("12.34", Decimal("12.34")),
        ("(0.51)", Decimal("-0.51")),
    ],
)
def test_parse_reported_number(text: str, expected: Decimal) -> None:
    assert parse_reported_number(text).value == expected


def test_parentheses_are_recorded_as_a_transformation() -> None:
    steps = parse_reported_number("(1,234)").steps
    assert [s.operation for s in steps] == ["parentheses_negative", "remove_thousands_separators"]


@pytest.mark.parametrize("dash", ["-", "\u2013", "\u2014", "--"])
def test_dash_is_nil_and_flagged(dash: str) -> None:
    parsed = parse_reported_number(dash)
    assert parsed.value == 0
    assert parsed.is_dash
    assert parsed.steps[0].operation == "dash_as_zero"


@pytest.mark.parametrize("text", ["1,23,456", "12,34", "1.2.3", "12a", "", "(1,234"])
def test_malformed_numbers_are_refused(text: str) -> None:
    with pytest.raises(NumberFormatError):
        parse_reported_number(text)


# --- periods ----------------------------------------------------------------


def test_quarter_column() -> None:
    period = parse_column_period("Quarter ended September 30, 2025", PL)
    assert period.period_type is PeriodType.QUARTER
    assert (period.start, period.end) == (date(2025, 7, 1), date(2025, 9, 30))


def test_nine_month_cumulative_column_is_year_to_date() -> None:
    period = parse_column_period("Nine months ended September 30, 2025", PL)
    assert period.period_type is PeriodType.YEAR_TO_DATE
    assert period.start == date(2025, 1, 1)


def test_half_year_is_six_months_not_a_year() -> None:
    period = parse_column_period("Half year ended 30 June 2025", PL)
    assert period.period_type is PeriodType.YEAR_TO_DATE
    assert period.start == date(2025, 1, 1)


def test_year_ended_is_annual() -> None:
    period = parse_column_period("Year ended December 31, 2024", PL)
    assert period.period_type is PeriodType.ANNUAL
    assert period.start == date(2024, 1, 1)


def test_balance_sheet_column_is_an_instant() -> None:
    period = parse_column_period("(Audited) December 31, 2024", FP)
    assert period.period_type is PeriodType.INSTANT
    assert period.start is None
    assert period.end == date(2024, 12, 31)


@pytest.mark.parametrize(
    ("header", "statement_type", "reason"),
    [
        ("September 30, 2025", PL, "does not state a period length"),
        ("Quarter ended", PL, "no date"),
        ("", PL, "not under any column heading"),
        ("Quarter ended September 30, 2025 June 30, 2025", PL, "more than one date"),
        ("Quarter ended / nine months ended September 30, 2025", PL, "several period lengths"),
        ("Nine months ended September 30, 2025", FP, "describes a duration"),
        ("Quarter ended February 30, 2025", PL, "not a valid date"),
    ],
)
def test_ambiguous_periods_are_refused(
    header: str, statement_type: StatementType, reason: str
) -> None:
    with pytest.raises(AmbiguousPeriodError, match=reason):
        parse_column_period(header, statement_type)


def test_months_before_handles_month_ends() -> None:
    assert months_before(date(2024, 2, 29), 3) == date(2023, 12, 1)
    assert months_before(date(2025, 6, 30), 6) == date(2025, 1, 1)


# --- units ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "scale"),
    [
        ("Rupees in thousand", Decimal(1000)),
        ("(Rupees '000)", Decimal(1000)),
        ("Rs. in million", Decimal(1_000_000)),
        ("(Rupees)", Decimal(1)),
        ("PKR", Decimal(1)),
    ],
)
def test_unit_declarations(text: str, scale: Decimal) -> None:
    unit = parse_unit_declaration(text)
    assert unit is not None
    assert (unit.currency, unit.scale) == ("PKR", scale)


@pytest.mark.parametrize("text", [None, "", "in thousand", "Rupees in thousand or million"])
def test_missing_or_contradictory_unit_is_unknown(text: str | None) -> None:
    assert parse_unit_declaration(text) is None


def test_row_marker_for_per_share_values() -> None:
    unit = row_currency_marker("Earnings per share - basic and diluted (Rupees)")
    assert unit is not None
    assert unit.scale == 1
    assert row_currency_marker("Earnings per share - basic") is None


# --- taxonomy ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "normalized"),
    [
        (
            "Net cash (used in) / generated from  Operating activities",
            "net cash generated from operating activities",
        ),
        (
            "Net cash generated from / (used in) operating activities",
            "net cash generated from operating activities",
        ),
        (
            "Net increase / (decrease) in cash & cash equivalents",
            "net increase in cash and cash equivalents",
        ),
        ("Earnings per share - basic (Rupees)", "earnings per share basic"),
        ("Revenue (Restated)", "revenue"),
        ("Turnover (gross of sales tax)", "turnover gross of sales tax"),
    ],
)
def test_normalize_label(raw: str, normalized: str) -> None:
    assert normalize_label(raw) == normalized


def test_lookup_is_scoped_to_the_statement_type() -> None:
    concept = lookup(PL, "Turnover - net")
    assert concept is not None
    assert concept.key == "revenue"
    assert lookup(FP, "Turnover - net") is None


def test_per_share_concepts_have_per_share_units() -> None:
    concept = lookup(PL, "Earnings per share - basic and diluted (Rupees)")
    assert concept is not None
    assert concept.unit is FactUnit.MONETARY_PER_SHARE


@pytest.mark.parametrize(
    ("label", "key"),
    [
        ("Net cash used in investing activities", "net_cash_from_investing_activities"),
        ("Net decrease in cash and cash equivalents", "net_change_in_cash"),
        ("Dividend paid", "dividends_paid"),
        ("Fixed capital expenditure", "capital_expenditure"),
    ],
)
def test_direction_labels_and_outflows_require_a_negative_value(label: str, key: str) -> None:
    concept = lookup(CF, label)
    assert concept is not None
    assert concept.key == key
    assert requires_negative(CF, label, concept)


def test_neutral_labels_do_not_require_a_sign() -> None:
    label = "Net cash generated from / (used in) operating activities"
    concept = lookup(CF, label)
    assert concept is not None
    assert not requires_negative(CF, label, concept)


@pytest.mark.parametrize(
    ("header", "months"),
    [
        ("Three month period ended March 31, 2026", 3),
        ("Six-month period ended June 30, 2026", 6),
        ("9 months ended September 30, 2026", 9),
    ],
)
def test_period_wording_variants(header: str, months: int) -> None:
    period = parse_column_period(header, PL)
    assert period.months == months


def test_month_and_day_without_a_space_are_read() -> None:
    period = parse_column_period("Nine month period ended September30, 2026", PL)
    assert period.end == date(2026, 9, 30)


def test_period_length_from_title_when_column_gives_only_a_date() -> None:
    title = "Statement of cash flows FOR THE THREE MONTH PERIOD ENDED MARCH 31, 2026"
    current = parse_column_period("March 31, 2026", CF, title=title)
    comparative = parse_column_period("March 31, 2025", CF, title=title)
    assert current.length_from_title
    assert (current.period_type, current.start) == (PeriodType.QUARTER, date(2026, 1, 1))
    assert comparative.start == date(2025, 1, 1)


def test_title_length_is_not_applied_to_a_different_date() -> None:
    title = "FOR THE THREE MONTH PERIOD ENDED MARCH 31, 2026"
    with pytest.raises(AmbiguousPeriodError):
        parse_column_period("December 31, 2025", CF, title=title)


def test_unknown_labels_are_not_guessed() -> None:
    assert lookup(PL, "Turnover (gross of sales tax)") is None
    assert lookup(PL, "Revenues") is None


def test_concept_keys_satisfy_the_fact_contract() -> None:
    import re  # noqa: PLC0415

    pattern = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)*$")
    assert all(pattern.match(c.key) for c in CONCEPTS)
    assert len({c.key for c in CONCEPTS}) == len(CONCEPTS)


@pytest.mark.parametrize(
    "header", ["Three months period ended 30.09.2026", "Quarter ended 30-09-2026"]
)
def test_numeric_dates_are_read_day_first(header: str) -> None:
    period = parse_column_period(header, StatementType.PROFIT_OR_LOSS)
    assert (period.period_type, period.start, period.end) == (
        PeriodType.QUARTER,
        date(2026, 7, 1),
        date(2026, 9, 30),
    )


def test_an_impossible_numeric_date_is_refused() -> None:
    with pytest.raises(AmbiguousPeriodError):
        parse_column_period("(Audited) 31.06.2026", StatementType.FINANCIAL_POSITION)


def test_a_scale_without_a_currency_needs_an_assumed_currency() -> None:
    assert parse_unit_declaration("(Amounts in thousand)") is None
    unit = parse_unit_declaration("(Amounts in thousand)", assumed_currency="PKR")
    assert unit is not None
    assert (unit.currency, unit.scale, unit.currency_stated) == ("PKR", Decimal(1000), False)
    stated = parse_unit_declaration("(Rupees in thousand)", assumed_currency="USD")
    assert stated is not None
    assert (stated.currency, stated.currency_stated) == ("PKR", True)
    # A currency is only ever assumed for a stated scale.
    assert parse_unit_declaration("(Amounts)", assumed_currency="PKR") is None


def test_a_year_only_column_takes_its_day_and_month_from_the_title() -> None:
    title = "STATEMENT OF PROFIT OR LOSS FOR THE YEAR ENDED JUNE 30, 2026"
    current = parse_column_period("2026", StatementType.PROFIT_OR_LOSS, title=title)
    prior = parse_column_period("2025", StatementType.PROFIT_OR_LOSS, title=title)
    assert (current.period_type, current.start, current.end) == (
        PeriodType.ANNUAL,
        date(2025, 7, 1),
        date(2026, 6, 30),
    )
    assert prior.end == date(2025, 6, 30)
    assert current.date_from_title
    assert current.length_from_title
    position = parse_column_period(
        "2025", StatementType.FINANCIAL_POSITION, title="AS AT JUNE 30, 2026"
    )
    assert (position.period_type, position.end) == (PeriodType.INSTANT, date(2025, 6, 30))


@pytest.mark.parametrize(
    ("header", "title"),
    [
        ("2026", None),
        ("2026", "STATEMENT OF PROFIT OR LOSS"),  # the title states no date
        ("2026 2025", "FOR THE YEAR ENDED JUNE 30, 2026"),  # two years in one heading
        ("2026", "AS AT JUNE 30, 2026 AND DECEMBER 31, 2025"),  # two dates in the title
        ("Note", "FOR THE YEAR ENDED JUNE 30, 2026"),
    ],
)
def test_a_year_only_column_needs_one_year_and_one_title_date(
    header: str, title: str | None
) -> None:
    with pytest.raises(AmbiguousPeriodError):
        parse_column_period(header, StatementType.FINANCIAL_POSITION, title=title)


def test_revenue_is_never_negative() -> None:
    (revenue,) = [c for c in CONCEPTS if c.key == "revenue"]
    assert revenue.inflow
    assert not any(c.inflow and c.outflow for c in CONCEPTS)
