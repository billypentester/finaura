"""Third-party page adapters and fiscal periods, on SYNTHETIC pages in the sources' formats."""

import json
from datetime import date
from decimal import Decimal

import httpx
import pytest

from finura.financials.enums import FactUnit, PeriodType, StatementScope
from finura.observations import periods
from finura.observations.service import reported_precision
from finura.observations.types import ExternalDataError, PeriodKind, ReportedValue
from finura.sources import psxterminal, scstrade, tickeranalysts
from tests.fixtures.external_pages import psxt_page, sc_grid, sc_page, ta_page, table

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


# --- scstrade -----------------------------------------------------------------

SC_INCOME = sc_grid(
    {"QYear": "Sales", "Q2025": "483,807", "Q2024": "411,254"},
    {"QYear": "Cost Of Sales", "Q2025": "334,927", "Q2024": "267,509"},
    {"QYear": "Taxation", "Q2025": "0", "Q2024": "23,958"},
    {"QYear": "Profit After Tax", "Q2025": "83,170", "Q2024": "84,379"},
    {"QYear": "EPS", "Q2025": "58.44", "Q2024": "59.29"},
    {"QYear": "Depreciation", "Q2025": "10,048", "Q2024": "7,462"},
    {"QYear": "Unknown Row", "Q2025": "1", "Q2024": "2"},
)
SC_QUARTER = sc_grid(
    {
        "Quarter_Year": "Sales",
        "3M_2026": "109552954.00",
        "Q1_2026": "109552954.00",
        "Q1_2025": "75697395.00",
        "1_Change": "44.72",
    },
)
SC_BALANCE = sc_grid(
    {"Quarter_Year": "Current Laibility", "Q4_2026": "0.00", "Q1_2026": "252267535.00"},
    {"Quarter_Year": "Paid Up Capital", "Q4_2026": "0.00", "Q1_2026": "14390230.00"},
)


def _sc_values(
    payload: object, kind: PeriodKind, scope: StatementScope | None = None
) -> dict[tuple[str, int, str], ReportedValue]:
    rows = scstrade._INCOME_ROWS if kind is PeriodKind.DURATION else scstrade._BALANCE_ROWS
    return {
        (v.field, v.fiscal_year, v.fiscal_period): v
        for v in scstrade.parse_grid(payload, grid="test", kind=kind, rows=rows, scope=scope)
    }


def test_scstrade_reads_thousands_and_negates_costs() -> None:
    values = _sc_values(SC_INCOME, PeriodKind.DURATION)

    sales = values[("income.sales", 2025, "FY")]
    assert (sales.concept, sales.value, sales.precision) == (
        "revenue",
        Decimal(483_807_000),
        Decimal(1000),
    )
    assert values[("income.cost_of_sales", 2024, "FY")].value == Decimal(-267_509_000)
    assert values[("income.taxation", 2024, "FY")].value == Decimal(-23_958_000)
    assert ("income.taxation", 2025, "FY") not in values  # zero: not reported
    eps = values[("income.eps", 2025, "FY")]
    assert (eps.value, eps.unit, eps.precision) == (
        Decimal("58.44"),
        FactUnit.MONETARY_PER_SHARE,
        Decimal("0.01"),
    )
    depreciation = values[("income.depreciation", 2025, "FY")]
    assert (depreciation.concept, depreciation.value) == ("depreciation", Decimal(10_048_000))
    # Standalone (no scope stated): profit after tax is the company's.
    assert values[("income.profit_after_tax", 2025, "FY")].concept == "profit_after_tax"
    assert not any(field == "Unknown Row" for field, _, _ in values)


def test_scstrade_consolidated_profit_after_tax_is_the_owners_share() -> None:
    values = _sc_values(SC_INCOME, PeriodKind.DURATION, StatementScope.CONSOLIDATED)

    profit = values[("income.profit_after_tax", 2025, "FY")]
    assert profit.concept is None
    assert profit.note is not None
    assert {v.scope for v in values.values()} == {StatementScope.CONSOLIDATED}


def test_scstrade_reads_discrete_quarters_and_balances() -> None:
    quarters = _sc_values(SC_QUARTER, PeriodKind.DURATION)
    assert set(quarters) == {("income.sales", 2026, "Q1"), ("income.sales", 2025, "Q1")}

    balances = _sc_values(SC_BALANCE, PeriodKind.INSTANT)
    liabilities = balances[("balance.current_liabilities", 2026, "Q1")]
    assert (liabilities.concept, liabilities.value) == (
        "total_current_liabilities",
        Decimal(252_267_535_000),
    )
    assert balances[("balance.paid_up_capital", 2026, "Q1")].concept is None
    assert ("balance.current_liabilities", 2026, "Q4") not in balances  # not yet published


SC_DISTRIBUTIONS = sc_grid(
    {"QYear": "Dividend", "Q2025": "217.00", "Q2024": "2320.00"},
    {"QYear": "Bonus", "Q2025": "0.00", "Q2024": "800.00"},
    {"QYear": "Right", "Q2025": "0.00", "Q2024": "0.00"},
)


def test_scstrade_reads_distributions_as_percentages_and_keeps_zeros() -> None:
    values = {
        (v.field, v.fiscal_year): v
        for v in scstrade.parse_grid(
            SC_DISTRIBUTIONS,
            grid="chart2",
            kind=PeriodKind.DURATION,
            rows=scstrade._DISTRIBUTION_ROWS,
            scope=StatementScope.CONSOLIDATED,
        )
    }

    assert len(values) == 6
    dividend = values[("distribution.cash_dividend", 2024)]
    assert (dividend.value, dividend.unit, dividend.precision, dividend.concept) == (
        Decimal("2320.00"),
        FactUnit.PERCENT,
        Decimal("0.01"),
        None,
    )
    assert values[("distribution.bonus", 2024)].value == Decimal(800)
    assert values[("distribution.bonus", 2025)].value == 0  # none, not "not reported"
    assert {v.scope for v in values.values()} == {None}  # the company's, not a scope's


@pytest.mark.parametrize(
    ("html", "expected"),
    [
        (
            sc_page("SYNTH - Synthetic Fertilizer Company Ltd. Consolidated"),
            StatementScope.CONSOLIDATED,
        ),
        (sc_page("SYNTH - Synthetic Fertilizer Company Ltd."), None),
    ],
)
def test_scstrade_scope_from_the_company_name(html: str, expected: StatementScope | None) -> None:
    assert scstrade.parse_scope(html, "SYNTH") is expected


@pytest.mark.parametrize(
    ("html", "message"),
    [
        ("<html></html>", "no company name"),
        (sc_page("OTHER - Other Company Ltd."), "another company"),
    ],
)
def test_scstrade_rejects_unexpected_pages(html: str, message: str) -> None:
    with pytest.raises(ExternalDataError, match=message):
        scstrade.parse_scope(html, "SYNTH")


def test_scstrade_rejects_unexpected_grids() -> None:
    with pytest.raises(ExternalDataError, match="not a list of rows"):
        _sc_values({"error": "x"}, PeriodKind.DURATION)
    with pytest.raises(ExternalDataError, match="not a number"):
        _sc_values(sc_grid({"QYear": "Sales", "Q2025": "n/a"}), PeriodKind.DURATION)


def test_scstrade_fetch_keeps_the_page_cookie_for_its_grid_requests() -> None:
    grids = {"chart1": SC_INCOME, "chart3": sc_grid(), "isq1": SC_QUARTER}
    posted: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(
                200,
                text=sc_page("SYNTH - Synthetic Fertilizer Company Ltd. Consolidated"),
                headers={"Set-Cookie": "ASP.NET_SessionId=abc; path=/"},
            )
        assert request.headers.get("cookie") == "ASP.NET_SessionId=abc"
        assert json.loads(request.content) == {"sym": "SYNTH"}
        grid = request.url.path.rsplit("/", 1)[1]
        posted.append(grid)
        return httpx.Response(200, json=grids.get(grid, sc_grid()))

    page = scstrade.fetch_page(
        "synth",
        base_url="https://scstrade.test/",
        timeout_seconds=5,
        retries=0,
        transport=httpx.MockTransport(handler),
    )

    assert posted == [
        "chart1",
        "chart2",
        "chart3",
        "isq1",
        "isq2",
        "isq3",
        "isq4",
        "chart5",
        "chart6",
    ]
    assert page.url == "https://scstrade.test/stockscreening/SS_CompanySnapShotYF.aspx?symbol=SYNTH"
    assert {v.scope for v in page.values} == {StatementScope.CONSOLIDATED}
    assert len(page.values) == 13  # 11 yearly income values (one zero skipped) + 2 quarterly


def test_scstrade_rejects_a_grid_that_is_not_json() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, text=sc_page("SYNTH - Synthetic Fertilizer Company Ltd."))
        return httpx.Response(200, text="<html>Runtime Error</html>")

    with pytest.raises(ExternalDataError, match="did not return JSON"):
        scstrade.fetch_page(
            "SYNTH",
            base_url="https://scstrade.test",
            timeout_seconds=5,
            retries=0,
            transport=httpx.MockTransport(handler),
        )
