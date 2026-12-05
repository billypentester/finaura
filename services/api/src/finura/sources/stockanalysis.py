"""Adapter for stockanalysis.com's PSX financial statement pages.

The income statement, balance sheet and cash flow statement pages
(``/quote/psx/{SYMBOL}/financials/{page}/``, and ``?p=quarterly`` for the last
twenty discrete quarters) embed their figures in the page as a JavaScript
object, ``financialData:{datekey:[...],fiscalYear:[...],revenue:[...],...}``:
one array per item, a column per period. ``robots.txt`` disallows only
``/e/`` and ``/p/``.

The data is S&P Global Market Intelligence's, in whole rupees: a statement
printed in thousands comes through exactly, so a figure's precision is one
rupee. Costs carry the sign company statements use, except cost of revenue
(positive). ``null`` means "not reported"; zeros are skipped too. A fiscal
year is labelled by the year it ends in, as Finura labels it; the trailing
twelve months column is not read.

The figures are consolidated where a company has subsidiaries, but the pages
do not say so; the scope is left to the evidence (``observations.service``).
Only items found equal to the companies' own statements are mapped (checked
2026-12-05 against verified facts of FFC, EFERT, OGDC, MARI and PPL); the rest
are kept unmapped. Revenue (MARI's differs), profit before tax and tax
(grouped differently around levies), finance cost, EPS, share capital (PPL's
leaves out its preference shares) and depreciation and amortisation (OGDC's
is broader than its statements') stay unmapped.
"""

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation

import httpx

from finura.financials.enums import FactUnit
from finura.observations.types import ExternalDataError, PeriodKind, ReportedValue, SourcePage
from finura.sources import http
from finura.sources.sarmaaya import validate_symbol

SOURCE_CODE = "stockanalysis"
PAGES = ("income-statement", "balance-sheet", "cash-flow-statement")

_RUPEE = Decimal(1)
_DATA = "financialData:{"
_ARRAY = re.compile(r"(?:^|,)([A-Za-z][A-Za-z0-9_]*):\[([^\[\]]*)\]")
# Numbers below one are printed without the leading zero (".928").
_TOKEN = re.compile(
    r'\s*("[^"]*"|null|void 0|-?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][-+]?\d+)?)\s*(?:,|$)'
)
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_QUARTER = re.compile(r"^Q[1-4]$")
_TRAILING = "TTM"


@dataclass(frozen=True)
class _Row:
    label: str
    concept: str | None
    sign: int = 1
    unit: FactUnit = FactUnit.MONETARY


# The page's item keys -> what they report.
_ROWS: dict[str, dict[str, _Row]] = {
    "income-statement": {
        "gp": _Row("Gross profit", "gross_profit"),
        "cor": _Row("Cost of revenue", "cost_of_sales", -1),
        "incomeEquity": _Row("Income from equity investments", "share_of_profit_of_associates"),
        "earningContinuing": _Row("Earnings from continuing operations", "profit_after_tax"),
        "revenue": _Row("Revenue", None),
        "interestExpense": _Row("Interest expense", None),
        "pretax": _Row("Pretax income", None),
        "taxexp": _Row("Income tax expense", None),
        "netinccmn": _Row("Net income to common", None),
        "ebitda": _Row("EBITDA", None),
        "epsBasic": _Row("EPS (basic)", None, unit=FactUnit.MONETARY_PER_SHARE),
    },
    "balance-sheet": {
        "cashneq": _Row("Cash and equivalents", "cash_and_bank_balances"),
        "assetsc": _Row("Total current assets", "total_current_assets"),
        "assets": _Row("Total assets", "total_assets"),
        "debtc": _Row("Short-term debt", "short_term_borrowings"),
        "currentPortDebt": _Row(
            "Current portion of long-term debt", "current_portion_of_long_term_borrowings"
        ),
        "currentCapLeases": _Row(
            "Current portion of leases", "current_portion_of_lease_liabilities"
        ),
        "currentLiabilities": _Row("Total current liabilities", "total_current_liabilities"),
        "debtnc": _Row("Long-term debt", "long_term_borrowings"),
        "capitalLeases": _Row("Long-term leases", "lease_liabilities"),
        "longTermDeferredTaxLiabilities": _Row(
            "Long-term deferred tax liabilities", "deferred_tax_liability"
        ),
        "liabilities": _Row("Total liabilities", "total_liabilities"),
        "minorityInterestBS": _Row("Minority interest", "non_controlling_interest"),
        "commonStock": _Row("Common stock", None),
        "equity": _Row("Shareholders' equity", None),
        "netPPE": _Row("Property, plant and equipment", None),
        "sharesOutTotalCommon": _Row("Shares outstanding", None, unit=FactUnit.SHARES),
    },
    "cash-flow-statement": {
        "ncfo": _Row("Operating cash flow", "net_cash_from_operating_activities"),
        "capex": _Row("Capital expenditures", "capital_expenditure"),
        "ncfi": _Row("Investing cash flow", "net_cash_from_investing_activities"),
        "ncff": _Row("Financing cash flow", "net_cash_from_financing_activities"),
        "commonDividendCF": _Row("Common dividends paid", "dividends_paid"),
        "totalDepAmorCF": _Row("Depreciation and amortisation", None),
        "otherAmortization": _Row("Other amortisation", None),
    },
}
_STATEMENTS = {
    "income-statement": "income",
    "balance-sheet": "balance",
    "cash-flow-statement": "cash_flow",
}


def _data_object(html: str) -> str:
    """The ``financialData`` object's text, braces excluded."""
    start = html.find(_DATA)
    if start < 0:
        raise ExternalDataError("stockanalysis: the page has no financial data")
    depth, quote = 0, False
    for index in range(start + len(_DATA) - 1, len(html)):
        char = html[index]
        if char == '"':
            quote = not quote
        elif quote:
            continue
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return html[start + len(_DATA) : index]
    raise ExternalDataError("stockanalysis: the financial data is not complete")


def _tokens(text: str, key: str) -> list[str | Decimal | None]:
    values: list[str | Decimal | None] = []
    position = 0
    while position < len(text):
        match = _TOKEN.match(text, position)
        if match is None:
            raise ExternalDataError(f"stockanalysis: '{key}' has a value that is not a number")
        token = match.group(1)
        if token.startswith('"'):
            values.append(token[1:-1])
        elif token in ("null", "void 0"):
            values.append(None)
        else:
            try:
                values.append(Decimal(token))
            except InvalidOperation as exc:
                raise ExternalDataError(f"stockanalysis: '{key}' has a bad number") from exc
        position = match.end()
    return values


def parse_arrays(html: str) -> dict[str, list[str | Decimal | None]]:
    """Every array in the page's ``financialData``, by key. Raises ``ExternalDataError``."""
    return {
        match.group(1): _tokens(match.group(2), match.group(1))
        for match in _ARRAY.finditer(_data_object(html))
    }


def _labels(arrays: dict[str, list[str | Decimal | None]], key: str) -> list[str]:
    labels = arrays.get(key)
    if labels is None or not all(isinstance(label, str) for label in labels):
        raise ExternalDataError(f"stockanalysis: the page has no '{key}' labels")
    return [label for label in labels if isinstance(label, str)]


def parse_page(html: str, page: str, *, quarterly: bool) -> list[ReportedValue]:
    """The mapped and kept items of one statement page. Raises ``ExternalDataError``."""
    arrays = parse_arrays(html)
    dates = _labels(arrays, "datekey")
    years = _labels(arrays, "fiscalYear")
    quarters = _labels(arrays, "fiscalQuarter")
    if not len(dates) == len(years) == len(quarters):
        raise ExternalDataError("stockanalysis: the period labels do not line up")
    kind = PeriodKind.INSTANT if page == "balance-sheet" else PeriodKind.DURATION
    values: list[ReportedValue] = []
    for key, row in _ROWS[page].items():
        column_values = arrays.get(key)
        if column_values is None:
            continue
        if len(column_values) != len(dates):
            raise ExternalDataError(f"stockanalysis: '{key}' does not line up with its periods")
        for date_label, year, quarter, value in zip(
            dates, years, quarters, column_values, strict=True
        ):
            if date_label == _TRAILING or value is None or not value:
                continue
            if isinstance(value, str) or not _DATE.match(date_label):
                raise ExternalDataError(f"stockanalysis: '{key}' has an unexpected column")
            if not (year.isdigit() and _QUARTER.match(quarter)):
                raise ExternalDataError("stockanalysis: a fiscal period label is not recognised")
            precise = row.unit is not FactUnit.MONETARY_PER_SHARE
            values.append(
                ReportedValue(
                    field=f"{_STATEMENTS[page]}.{key}",
                    label=row.label,
                    concept=row.concept,
                    kind=kind,
                    fiscal_year=int(year),
                    fiscal_period=quarter if quarterly else "FY",
                    # Whole rupees (or shares); figures carry float noise ("…000.000002").
                    value=row.sign * (value.quantize(_RUPEE) if precise else value),
                    unit=row.unit,
                    precision=_RUPEE if precise else Decimal("0.000001"),
                    note=None,
                )
            )
    return values


def fetch_page(
    symbol: str,
    *,
    base_url: str,
    timeout_seconds: float,
    retries: int,
    transport: httpx.BaseTransport | None = None,
) -> SourcePage:
    symbol = validate_symbol(symbol)
    base = f"{base_url.rstrip('/')}/quote/psx/{symbol}/financials"
    values: list[ReportedValue] = []
    with http.client(
        accept="text/html", timeout_seconds=timeout_seconds, transport=transport
    ) as session:
        for page in PAGES:
            for quarterly in (False, True):
                html = http.send(
                    session,
                    "GET",
                    f"{base}/{page}/",
                    params={"p": "quarterly"} if quarterly else None,
                    retries=retries,
                    error=ExternalDataError,
                    source_name="stockanalysis",
                ).text
                values += parse_page(html, page, quarterly=quarterly)
    if not values:
        raise ExternalDataError("stockanalysis: the pages have no financial statements")
    return SourcePage(
        source_code=SOURCE_CODE,
        symbol=symbol,
        url=f"{base}/",
        retrieved_at=datetime.now(UTC),
        values=tuple(values),
    )
