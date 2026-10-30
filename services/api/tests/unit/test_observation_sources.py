"""Third-party page adapters and fiscal periods, on SYNTHETIC pages in the sources' formats."""

from datetime import date
from decimal import Decimal

import pytest

from finura.financials.enums import FactUnit, PeriodType
from finura.observations import periods
from finura.observations.service import reported_precision
from finura.observations.types import ExternalDataError, PeriodKind, ReportedValue
from finura.sources import psxterminal, tickeranalysts
from tests.fixtures.external_pages import psxt_page, ta_page, table

# --- fiscal periods -----------------------------------------------------------


@pytest.mark.parametrize(
    ("year", "period", "year_end", "expected"),
    [
        (2026, "Q1", 12, (PeriodType.QUARTER, date(2026, 1, 1), date(2026, 3, 31))),
        (2025, "Q4", 12, (PeriodType.QUARTER, date(2025, 10, 1), date(2025, 12, 31))),
        (2025, "FY", 12, (PeriodType.ANNUAL, date(2025, 1, 1), date(2025, 12, 31))),
        # June year end: FY2026 runs July 2025 to June 2026.
        (2026, "Q1", 6, (PeriodType.QUARTER, date(2025, 7, 1), date(2025, 9, 30))),
        (2026, "Q3", 6, (PeriodType.QUARTER, date(2026, 1, 1), date(2026, 3, 31))),
        (2026, "FY", 6, (PeriodType.ANNUAL, date(2025, 7, 1), date(2026, 6, 30))),
    ],
)
def test_durations(year: int, period: str, year_end: int, expected: tuple[object, ...]) -> None:
    found = periods.duration(year, period, year_end)
    assert (found.period_type, found.start, found.end) == expected


def test_instants_close_the_quarter() -> None:
    assert periods.instant(2026, "Q2", 6).end == date(2025, 12, 31)
    assert periods.instant(2024, "Q1", 12) == periods.Period(
        PeriodType.INSTANT, None, date(2024, 3, 31)
    )
    assert periods.instant(2024, "FY", 2).end == date(2024, 2, 29)  # leap year


def test_reported_precision() -> None:
    assert reported_precision("613,298,162", Decimal(1000)) == Decimal(1000)
    assert reported_precision("13.62", Decimal(1)) == Decimal("0.01")
    assert reported_precision("(1,234.5)", None) == Decimal("0.1")


# --- tickeranalysts -----------------------------------------------------------


INCOME = {
    "company_id": "SYNTH",
    "fiscal_year": 2025,
    "fiscal_period": "Q3",
    "revenue": 40000000,
    "taxation": -4000000,
    "eps_basic": 5.5,
    "operating_profit": 12500000,
    "dps": None,
}


def _by_field(values: list[ReportedValue]) -> dict[str, ReportedValue]:
    return {v.field: v for v in values}


def test_tickeranalysts_maps_statements_with_their_scale_and_precision() -> None:
    page = ta_page(
        incomeStatements=[INCOME],
        balanceSheets=[
            {
                "company_id": "SYNTH",
                "fiscal_year": 2025,
                "fiscal_period": "Q3",
                "total_assets": 250000000,
            }
        ],
        cashFlows=[
            {
                "company_id": "SYNTH",
                "fiscal_year": 2024,
                "fiscal_period": "FY",
                "cash_from_operations": 30,
            }
        ],
    )
    values = _by_field(tickeranalysts.parse_page(page, "SYNTH"))

    revenue = values["incomeStatements.revenue"]
    assert (revenue.concept, revenue.value, revenue.precision) == (
        "revenue",
        Decimal(40000000),
        Decimal(10**6),
    )
    assert (revenue.kind, revenue.fiscal_year, revenue.fiscal_period) == (
        PeriodKind.DURATION,
        2025,
        "Q3",
    )
    assert values["incomeStatements.taxation"].concept == "income_tax_expense"
    eps = values["incomeStatements.eps_basic"]
    assert (eps.value, eps.unit, eps.precision) == (
        Decimal("5.5"),
        FactUnit.MONETARY_PER_SHARE,
        Decimal("0.01"),
    )
    assert values["incomeStatements.operating_profit"].concept is None  # kept, not mapped
    assert "incomeStatements.dps" not in values  # no figure, no value
    assert values["balanceSheets.total_assets"].kind is PeriodKind.INSTANT
    # Cash flows are reported in millions.
    assert values["cashFlows.cash_from_operations"].value == Decimal(30_000_000)


@pytest.mark.parametrize(
    ("page", "message"),
    [
        ("<html>no data</html>", "no embedded data"),
        (ta_page(other=[{"a": 1}]), "no financial statements"),
        (ta_page(incomeStatements=[{**INCOME, "company_id": "OTHER"}]), "another company"),
        (ta_page(incomeStatements=[{**INCOME, "fiscal_period": "H1"}]), "unknown period"),
        (ta_page(incomeStatements=[{**INCOME, "revenue": "40m"}]), "not a number"),
    ],
)
def test_tickeranalysts_rejects_unexpected_pages(page: str, message: str) -> None:
    with pytest.raises(ExternalDataError, match=message):
        tickeranalysts.parse_page(page, "SYNTH")


# --- psxterminal ----------------------------------------------------------------


INCOME_TABLE = table(
    ("", "FY2025", "FY2024", ""),
    ("Total Revenue", "483.81B", "411.25B", ""),
    ("Net Income", "83.17B", "-", ""),
    ("EPS (Basic)", "58.44", "60.10", ""),
    ("Gross Margin", "29.27%", "33.41%", ""),
)
BALANCE_TABLE = table(
    ("", "FY2025", "FY2024", ""),
    ("Current Assets",),
    ("Total Assets", "1.85T", "613.30B", ""),
    ("Additional Paid-In Capital", "40.00M", "40.00M", ""),
)
CASH_TABLE = table(
    ("", "FY2025", "FY2024", ""),
    ("Capital Expenditures", "-26.08B", "-13.76B", ""),
    ("Operating CF Per Share", "49.03", "94.32", ""),
)


def test_psxterminal_reads_amounts_with_their_suffix_precision() -> None:
    values = {
        (v.field, v.fiscal_year): v
        for v in psxterminal.parse_page(psxt_page(INCOME_TABLE, BALANCE_TABLE, CASH_TABLE))
    }

    revenue = values[("Total Revenue", 2025)]
    assert (revenue.concept, revenue.value, revenue.precision) == (
        "revenue",
        Decimal("483810000000"),
        Decimal(10**7),
    )
    assert values[("Total Assets", 2025)].precision == Decimal(10**10)  # "1.85T"
    assert values[("Total Assets", 2024)].kind is PeriodKind.INSTANT
    assert values[("Additional Paid-In Capital", 2025)].value == Decimal(40_000_000)
    assert values[("Capital Expenditures", 2025)].value == Decimal("-26080000000")
    assert values[("EPS (Basic)", 2025)].unit is FactUnit.MONETARY_PER_SHARE
    assert values[("Operating CF Per Share", 2025)].unit is FactUnit.MONETARY_PER_SHARE
    assert values[("Net Income", 2025)].concept is None  # after minority interest: not mapped
    assert ("Net Income", 2024) not in values  # "-" is not a figure
    assert ("Gross Margin", 2025) not in values  # percentages are not amounts
    assert all(v.fiscal_year != 2099 for v in values.values())  # other panels are ignored


@pytest.mark.parametrize(
    ("page", "message"),
    [
        ("<div>nothing</div>", "no financials panel"),
        (psxt_page(INCOME_TABLE), "expected 3 statement tables"),
        (
            psxt_page(table(("", "2025"), ("Total Revenue", "1B")), BALANCE_TABLE, CASH_TABLE),
            "no fiscal-year columns",
        ),
    ],
)
def test_psxterminal_rejects_unexpected_pages(page: str, message: str) -> None:
    with pytest.raises(ExternalDataError, match=message):
        psxterminal.parse_page(page)
