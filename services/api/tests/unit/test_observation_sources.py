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
from finura.sources import pypsx, scstrade, stockanalysis
from tests.fixtures.external_pages import sa_page, sc_grid, sc_page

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


# --- stockanalysis.com ------------------------------------------------------------

SA_ANNUAL_LABELS: dict[str, list[object]] = {
    "datekey": ["TTM", "2025-12-31", "2024-12-31"],
    "fiscalYear": ["2026", "2025", "2024"],
    "fiscalQuarter": ["Q3", "Q4", "Q4"],
}


def _sa_values(
    page: str, *, quarterly: bool = False, **arrays: list[object]
) -> dict[tuple[str, int, str], ReportedValue]:
    html = sa_page(**(arrays if "datekey" in arrays else {**SA_ANNUAL_LABELS, **arrays}))
    return {
        (v.field, v.fiscal_year, v.fiscal_period): v
        for v in stockanalysis.parse_page(html, page, quarterly=quarterly)
    }


def test_stockanalysis_reads_whole_rupees_and_skips_the_trailing_year() -> None:
    values = _sa_values(
        "cash-flow-statement",
        ncfo=[93299565000, 53550844000, 128432720000],
        capex=[-41997000000, None, -17139988000.000002],
        totalDepAmorCF=[11409000000, 10103108000, 7462378000],
    )

    operating = values[("cash_flow.ncfo", 2025, "FY")]
    assert (operating.concept, operating.value, operating.precision) == (
        "net_cash_from_operating_activities",
        Decimal(53_550_844_000),
        Decimal(1),
    )
    assert operating.kind is PeriodKind.DURATION
    assert operating.scope is None  # the page does not say; left to the evidence
    assert ("cash_flow.ncfo", 2026, "FY") not in values  # trailing twelve months
    assert ("cash_flow.capex", 2025, "FY") not in values  # null: not reported
    assert values[("cash_flow.capex", 2024, "FY")].value == Decimal(-17_139_988_000)
    assert values[("cash_flow.totalDepAmorCF", 2025, "FY")].concept is None  # kept, unmapped


def test_stockanalysis_negates_cost_of_revenue_and_leaves_revenue_unmapped() -> None:
    values = _sa_values(
        "income-statement",
        revenue=[1, 483807560000, 411254410000],
        cor=[1, 335002892000, 267559553000],
        earningContinuing=[1, 83170819000, 0],
    )

    assert values[("income.cor", 2025, "FY")].value == Decimal(-335_002_892_000)
    assert values[("income.cor", 2025, "FY")].concept == "cost_of_sales"
    assert values[("income.revenue", 2025, "FY")].concept is None
    assert values[("income.earningContinuing", 2025, "FY")].concept == "profit_after_tax"
    assert ("income.earningContinuing", 2024, "FY") not in values  # zero: skipped


def test_stockanalysis_reads_quarter_end_balances() -> None:
    values = _sa_values(
        "balance-sheet",
        quarterly=True,
        datekey=["2026-09-30", "2026-06-30"],
        fiscalYear=["2027", "2026"],
        fiscalQuarter=["Q1", "Q4"],
        liabilities=[350000000000, 333279290000],
        sharesOutTotalCommon=[4300928400, 4300928400],
    )

    liabilities = values[("balance.liabilities", 2027, "Q1")]
    assert (liabilities.concept, liabilities.kind) == ("total_liabilities", PeriodKind.INSTANT)
    shares = values[("balance.sharesOutTotalCommon", 2026, "Q4")]
    assert (shares.concept, shares.unit) == (None, FactUnit.SHARES)


@pytest.mark.parametrize(
    ("html", "message"),
    [
        ("<html>no data</html>", "has no financial data"),
        ("<script>financialData:{datekey:[1]", "not complete"),
        (sa_page(datekey=["2025-12-31"], fiscalYear=["2025"]), "no 'fiscalQuarter' labels"),
        (
            sa_page(**SA_ANNUAL_LABELS, ncfo=[1, 2]),
            "'ncfo' does not line up",
        ),
        (
            sa_page(
                datekey=["TTM", "Dec 2025"],
                fiscalYear=["2026", "2025"],
                fiscalQuarter=["Q3", "Q4"],
                ncfo=[1, 2],
            ),
            "unexpected column",
        ),
        (sa_page(**SA_ANNUAL_LABELS, ncfo=[1, "x", 3]), "unexpected column"),
    ],
)
def test_stockanalysis_rejects_unexpected_pages(html: str, message: str) -> None:
    with pytest.raises(ExternalDataError, match=message):
        stockanalysis.parse_page(html, "cash-flow-statement", quarterly=False)


def test_stockanalysis_fetch_reads_every_statement_annual_and_quarterly() -> None:
    requested: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(f"{request.url.path}?{request.url.query.decode()}")
        return httpx.Response(200, text=sa_page(**SA_ANNUAL_LABELS, ncfo=[3, 2, 1]))

    page = stockanalysis.fetch_page(
        "synth",
        base_url="https://stockanalysis.test/",
        timeout_seconds=5,
        retries=0,
        transport=httpx.MockTransport(handler),
    )

    base = "/quote/psx/SYNTH/financials"
    assert requested == [
        f"{base}/income-statement/?",
        f"{base}/income-statement/?p=quarterly",
        f"{base}/balance-sheet/?",
        f"{base}/balance-sheet/?p=quarterly",
        f"{base}/cash-flow-statement/?",
        f"{base}/cash-flow-statement/?p=quarterly",
    ]
    assert page.url == "https://stockanalysis.test/quote/psx/SYNTH/financials/"
    # Only the cash flow pages have ncfo: two years each, annual and quarterly.
    assert len(page.values) == 4


def test_stockanalysis_reads_numbers_as_the_page_prints_them() -> None:
    arrays = stockanalysis.parse_arrays(
        '<script>financialData:{datekey:["2025-12-31","2024-12-31"],'
        'fcfps:[.928,-.5],ncfo:[1.2e3,null],note:[void 0,"x"]}</script>'
    )

    assert arrays["fcfps"] == [Decimal(".928"), Decimal("-0.5")]
    assert arrays["ncfo"] == [Decimal(1200), None]
    assert arrays["note"] == [None, "x"]


# --- pyPSX -----------------------------------------------------------------------

PYPSX_ROWS: list[dict[str, object]] = [
    {"statement": "income_statement", "item": "Sales", "year": "2025", "value": 432410443000.0},
    {
        "statement": "income_statement",
        "item": "Financial Charges",
        "year": "2025",
        "value": 6517974000.0,
    },
    {"statement": "income_statement", "item": "Tax", "year": "2025", "value": 47299818000.0},
    {"statement": "income_statement", "item": "EPS", "year": "2025", "value": 51.69},
    {"statement": "balance_sheet", "item": "Total Assets", "year": "2025", "value": 437485133000.0},
    {"statement": "balance_sheet", "item": "Preferred Equity", "year": "2025", "value": 0.0},
    {"statement": "balance_sheet", "item": "Trade Debts", "year": "2024", "value": 0.0},
    {
        "statement": "cash_flow",
        "item": "Operating Cash Flow",
        "year": "2025",
        "value": 36971083000.0,
    },
    {"statement": "ratio", "item": "ROE", "year": "2025", "value": 0.54},
]


def test_pypsx_maps_whole_thousands_and_negates_costs() -> None:
    values = {(v.field, v.fiscal_year): v for v in pypsx.parse_rows(PYPSX_ROWS)}

    sales = values[("income_statement.Sales", 2025)]
    assert (sales.concept, sales.value, sales.precision, sales.fiscal_period) == (
        "revenue",
        Decimal(432_410_443_000),
        Decimal(1000),
        "FY",
    )
    assert sales.scope is None  # not stated; left to the evidence
    assert values[("income_statement.Financial Charges", 2025)].value == Decimal(-6_517_974_000)
    tax = values[("income_statement.Tax", 2025)]
    assert (tax.concept, tax.value) == (None, Decimal(-47_299_818_000))  # kept, unmapped
    eps = values[("income_statement.EPS", 2025)]
    assert (eps.unit, eps.precision) == (FactUnit.MONETARY_PER_SHARE, Decimal("0.01"))
    assert values[("balance_sheet.Total Assets", 2025)].kind is PeriodKind.INSTANT
    assert values[("cash_flow.Operating Cash Flow", 2025)].concept == (
        "net_cash_from_operating_activities"
    )
    # Unknown items, zeros and ratios are not read.
    assert len(values) == 6


@pytest.mark.parametrize(
    ("rows", "message"),
    [
        ([{"item": "Sales", "year": "2025", "value": 1.0}], "no statement or item"),
        (
            [{"statement": "income_statement", "item": "Sales", "year": "FY25", "value": 1.0}],
            "not a year",
        ),
        (
            [{"statement": "income_statement", "item": "Sales", "year": "2025", "value": "n/a"}],
            "not a number",
        ),
    ],
)
def test_pypsx_rejects_unexpected_rows(rows: list[dict[str, object]], message: str) -> None:
    with pytest.raises(ExternalDataError, match=message):
        pypsx.parse_rows(rows)


def test_pypsx_fetch_sends_the_key_and_follows_the_cursor() -> None:
    seen: list[tuple[str | None, str | None, str | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(
            (
                request.headers.get("PYPSX-API-KEY-ID"),
                request.headers.get("PYPSX-API-SECRET-KEY"),
                request.url.params.get("cursor"),
            )
        )
        if request.url.params.get("cursor") is None:
            return httpx.Response(200, json={"data": PYPSX_ROWS[:4], "next_cursor": "page2"})
        return httpx.Response(200, json={"data": PYPSX_ROWS[4:], "next_cursor": None})

    page = pypsx.fetch_page(
        "synth",
        base_url="https://pypsx.test/",
        key_id="PK_TEST",
        secret_key="not-a-real-secret",
        timeout_seconds=5,
        retries=0,
        transport=httpx.MockTransport(handler),
    )

    assert seen == [
        ("PK_TEST", "not-a-real-secret", None),
        ("PK_TEST", "not-a-real-secret", "page2"),
    ]
    assert page.url == "https://pypsx.test/v1/fundamentals/SYNTH"
    assert len(page.values) == 6


def test_pypsx_wrong_key_is_reported_without_the_key() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"detail": "Invalid paper API secret."})

    with pytest.raises(ExternalDataError, match="pyPSX answered HTTP 401") as raised:
        pypsx.fetch_page(
            "SYNTH",
            base_url="https://pypsx.test",
            key_id="PK_TEST",
            secret_key="not-a-real-secret",
            timeout_seconds=5,
            retries=0,
            transport=httpx.MockTransport(handler),
        )
    assert "not-a-real-secret" not in str(raised.value)
