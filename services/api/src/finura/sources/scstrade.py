"""Adapter for scstrade.com company financials pages.

The yearly (``SS_CompanySnapShotYF.aspx``) and quarterly
(``SS_CompanySnapShotQF.aspx``) financials pages fill their tables with JSON
they request from themselves (``POST <page>/chart1`` with ``{"sym": SYMBOL}``),
and some of those requests need the session cookie the page sets. Finura
loads each page and makes the same requests. The site has no robots.txt.

Amounts are in PKR thousands, so a figure's precision is PKR 1,000. Costs are
printed as positive numbers and are negated to the sign company statements
use. A zero means "not reported" (a quarter not yet published, or a period
the source has no tax figure for), so zeros are skipped. A symbol's figures
cover one statement scope; the company name on the page ends in
"Consolidated" when that is the scope.

The yearly page also lists each fiscal year's distributions (``chart2``) as
percentages of face value: cash dividends, bonus issues and right issues,
for the fiscal year they were declared for. There a zero means "none", so
zeros are kept, and the figures belong to the company, not to a scope.
"""

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from html import unescape

import httpx

from finura.financials.enums import FactUnit, StatementScope
from finura.observations.types import ExternalDataError, PeriodKind, ReportedValue, SourcePage
from finura.sources import http
from finura.sources.sarmaaya import validate_symbol

SOURCE_CODE = "scstrade"
YEARLY_PAGE = "stockscreening/SS_CompanySnapShotYF.aspx"
QUARTERLY_PAGE = "stockscreening/SS_CompanySnapShotQF.aspx"

_THOUSAND = Decimal(1000)
_CENT = Decimal("0.01")
_COMPANY_NAME = re.compile(r'id="ContentPlaceHolder1_lbl_companyname"[^>]*>([^<]*)<')
_ANNUAL_COLUMN = re.compile(r"^Q(\d{4})$")
_QUARTER_COLUMN = re.compile(r"^Q([1-4])_(\d{4})$")
_ROW_LABEL_KEYS = ("QYear", "Quarter_Year")

_EQUITY_NOTE = (
    "The source's total equity can include reserves a company prints outside its "
    "equity subtotal (FFC: share in revaluation reserve of associates)."
)
_CASH_NOTE = "Matches cash and bank balances on FFC's statement (not cash and cash equivalents)."
_NON_CURRENT_NOTE = "The source calls total non-current assets 'fixed assets'."
_OWNERS_NOTE = "Consolidated: the source's profit after tax is the owners' share only."


@dataclass(frozen=True)
class _Row:
    field: str
    label: str
    concept: str | None
    sign: int = 1
    unit: FactUnit = FactUnit.MONETARY
    note: str | None = None
    distribution: bool = False
    """A distribution percentage: zeros mean "none" and are kept; no statement scope."""


# Row labels as printed (lower case, the source's spelling corrected) -> what they report.
_INCOME_ROWS: dict[str, _Row] = {
    "sales": _Row("income.sales", "Sales", "revenue"),
    "cost of sales": _Row("income.cost_of_sales", "Cost of sales", "cost_of_sales", -1),
    "gross profit": _Row("income.gross_profit", "Gross profit", "gross_profit"),
    "other income": _Row("income.other_income", "Other income", "other_income"),
    "finance cost": _Row("income.finance_cost", "Finance cost", "finance_costs", -1),
    "profit before tax": _Row("income.profit_before_tax", "Profit before tax", "profit_before_tax"),
    "taxation": _Row("income.taxation", "Taxation", "income_tax_expense", -1),
    "eps": _Row("income.eps", "EPS", "eps_basic", unit=FactUnit.MONETARY_PER_SHARE),
    # Positive, as added back in a cash flow statement (EV/EBITDA uses them).
    "depreciation": _Row("income.depreciation", "Depreciation", "depreciation"),
    "amortization": _Row("income.amortization", "Amortisation", "amortisation"),
    # Kept, but not mapped: the source's operating profit and EBITDA are not defined
    # as on the companies' statements.
    "operating profit": _Row("income.operating_profit", "Operating profit", None),
    "operating profit (ebit)": _Row("income.operating_profit", "Operating profit", None),
    "ebitda": _Row("income.ebitda", "EBITDA", None),
}
_PROFIT_AFTER_TAX = _Row("income.profit_after_tax", "Profit after tax", "profit_after_tax")

_BALANCE_ROWS: dict[str, _Row] = {
    "cash": _Row("balance.cash", "Cash", "cash_and_bank_balances", note=_CASH_NOTE),
    "current asset": _Row("balance.current_assets", "Current assets", "total_current_assets"),
    "fixed asset": _Row(
        "balance.fixed_assets", "Fixed assets", "total_non_current_assets", note=_NON_CURRENT_NOTE
    ),
    "total assets": _Row("balance.total_assets", "Total assets", "total_assets"),
    "current liability": _Row(
        "balance.current_liabilities", "Current liabilities", "total_current_liabilities"
    ),
    "fixed liability": _Row(
        "balance.non_current_liabilities",
        "Non-current liabilities",
        "total_non_current_liabilities",
    ),
    "total liabilities": _Row(
        "balance.total_liabilities", "Total liabilities", "total_liabilities"
    ),
    "total equity": _Row("balance.total_equity", "Total equity", "total_equity", note=_EQUITY_NOTE),
    # Kept, but not mapped: "inventory" and "investments" group items differently from
    # company statements, and paid-up capital is worked out from the share count
    # (FFC: 14,390,230 thousand against 14,390,232 on its balance sheet).
    "inventory": _Row("balance.inventory", "Inventory", None),
    "investments": _Row("balance.investments", "Investments", None),
    "paid up capital": _Row("balance.paid_up_capital", "Paid-up capital", None),
}

# Percentages of face value, for the fiscal year declared for (read by dividends.analysis).
_DISTRIBUTION_ROWS: dict[str, _Row] = {
    label: _Row(f"distribution.{key}", name, None, unit=FactUnit.PERCENT, distribution=True)
    for label, key, name in (
        ("dividend", "cash_dividend", "Cash dividend (% of face value)"),
        ("bonus", "bonus", "Bonus issue (% of face value)"),
        ("right", "right", "Right issue (% of face value)"),
    )
}

# page -> grids requested by it: (grid, period kind, rows)
_GRIDS: dict[str, tuple[tuple[str, PeriodKind, dict[str, _Row]], ...]] = {
    YEARLY_PAGE: (
        ("chart1", PeriodKind.DURATION, _INCOME_ROWS),
        ("chart2", PeriodKind.DURATION, _DISTRIBUTION_ROWS),
        ("chart3", PeriodKind.INSTANT, _BALANCE_ROWS),
    ),
    QUARTERLY_PAGE: (
        *((f"isq{quarter}", PeriodKind.DURATION, _INCOME_ROWS) for quarter in range(1, 5)),
        ("chart5", PeriodKind.INSTANT, _BALANCE_ROWS),  # this fiscal year's quarters
        ("chart6", PeriodKind.INSTANT, _BALANCE_ROWS),  # last fiscal year's quarters
    ),
}


def parse_scope(html: str, symbol: str) -> StatementScope | None:
    """The scope the page states for the symbol's figures; ``None`` when it does not say."""
    match = _COMPANY_NAME.search(html)
    if match is None:
        raise ExternalDataError("scstrade: the page has no company name")
    name = unescape(match.group(1)).strip()
    if not name.upper().startswith(f"{symbol} -"):
        raise ExternalDataError("scstrade: the page is for another company")
    return StatementScope.CONSOLIDATED if name.lower().endswith(" consolidated") else None


def _period(column: str) -> tuple[int, str] | None:
    """``Q2025`` is fiscal year 2025, ``Q3_2026`` its third quarter; other columns
    (year-to-date totals, percentage changes) are not read."""
    if match := _ANNUAL_COLUMN.match(column):
        return int(match.group(1)), "FY"
    if match := _QUARTER_COLUMN.match(column):
        return int(match.group(2)), f"Q{match.group(1)}"
    return None


def _amount(text: object, grid: str) -> Decimal:
    if not isinstance(text, str):
        raise ExternalDataError(f"scstrade: '{grid}' has a value that is not text")
    try:
        return Decimal(text.replace(",", "").strip())
    except InvalidOperation as exc:
        raise ExternalDataError(f"scstrade: '{grid}' has a value that is not a number") from exc


def _records(payload: object, grid: str) -> list[dict[str, object]]:
    records = payload.get("d") if isinstance(payload, dict) else None
    if not isinstance(records, list) or not all(isinstance(r, dict) for r in records):
        raise ExternalDataError(f"scstrade: '{grid}' is not a list of rows")
    return records


def _row_label(record: dict[str, object]) -> str | None:
    for key in _ROW_LABEL_KEYS:
        label = record.get(key)
        if isinstance(label, str):
            return label.strip().lower().replace("laibility", "liability")
    return None


def parse_grid(
    payload: object,
    *,
    grid: str,
    kind: PeriodKind,
    rows: dict[str, _Row],
    scope: StatementScope | None,
) -> list[ReportedValue]:
    """Every non-zero value in one grid's response. Raises ``ExternalDataError``."""
    values: list[ReportedValue] = []
    for record in _records(payload, grid):
        label = _row_label(record)
        row = rows.get(label) if label else None
        if label == "profit after tax":
            row = (
                _Row(_PROFIT_AFTER_TAX.field, _PROFIT_AFTER_TAX.label, None, note=_OWNERS_NOTE)
                if scope is StatementScope.CONSOLIDATED
                else _PROFIT_AFTER_TAX
            )
        if row is None:
            continue
        in_thousands = row.unit is FactUnit.MONETARY
        for column, text in record.items():
            period = _period(column)
            if period is None:
                continue
            amount = _amount(text, grid)
            if not amount and not row.distribution:
                continue
            values.append(
                ReportedValue(
                    field=row.field,
                    label=row.label,
                    concept=row.concept,
                    kind=kind,
                    fiscal_year=period[0],
                    fiscal_period=period[1],
                    value=row.sign * (amount * _THOUSAND if in_thousands else amount),
                    unit=row.unit,
                    precision=_THOUSAND if in_thousands else _CENT,
                    note=row.note,
                    scope=None if row.distribution else scope,
                )
            )
    return values


def _read_page(
    session: httpx.Client, url: str, symbol: str, page: str, *, retries: int
) -> tuple[StatementScope | None, list[ReportedValue]]:
    html = http.send(
        session,
        "GET",
        url,
        params={"symbol": symbol},
        retries=retries,
        error=ExternalDataError,
        source_name="scstrade",
    ).text
    scope = parse_scope(html, symbol)
    values: list[ReportedValue] = []
    for grid, kind, rows in _GRIDS[page]:
        response = http.send(
            session,
            "POST",
            f"{url}/{grid}",
            json={"sym": symbol},
            headers={"Accept": "application/json", "Referer": f"{url}?symbol={symbol}"},
            retries=retries,
            error=ExternalDataError,
            source_name="scstrade",
        )
        try:
            payload = response.json()
        except ValueError as exc:
            raise ExternalDataError(f"scstrade: '{grid}' did not return JSON") from exc
        values += parse_grid(payload, grid=grid, kind=kind, rows=rows, scope=scope)
    return scope, values


def fetch_page(
    symbol: str,
    *,
    base_url: str,
    timeout_seconds: float,
    retries: int,
    transport: httpx.BaseTransport | None = None,
) -> SourcePage:
    symbol = validate_symbol(symbol)
    base = base_url.rstrip("/")
    values: list[ReportedValue] = []
    with http.client(
        accept="text/html", timeout_seconds=timeout_seconds, transport=transport
    ) as session:
        scopes = set()
        for page in (YEARLY_PAGE, QUARTERLY_PAGE):
            scope, found = _read_page(session, f"{base}/{page}", symbol, page, retries=retries)
            scopes.add(scope)
            values += found
    if len(scopes) > 1:
        raise ExternalDataError("scstrade: the yearly and quarterly pages name different scopes")
    if not values:
        raise ExternalDataError("scstrade: the pages have no financial statements")
    return SourcePage(
        source_code=SOURCE_CODE,
        symbol=symbol,
        url=f"{base}/{YEARLY_PAGE}?symbol={symbol}",
        retrieved_at=datetime.now(UTC),
        values=tuple(values),
    )
