"""Adapter for psxterminal.com company financials pages.

``/financials/{SYMBOL}`` renders the last two fiscal years of the income
statement, balance sheet and cash flow statement as HTML tables. Only that
page is fetched: the site's ``/api/financials`` and similar paths are
disallowed by its robots.txt.

Amounts are printed with two decimals and a scale suffix ("483.81B"), so a
figure's precision is one hundredth of its scale. The vendor regroups line
items (its "cash and equivalents" excludes bank deposits FFC reports as
cash), so only clearly defined totals are mapped to concepts.
"""

import re
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser

import httpx

from finura.financials.enums import FactUnit
from finura.observations.types import ExternalDataError, PeriodKind, ReportedValue, SourcePage
from finura.sources import http
from finura.sources.sarmaaya import validate_symbol

SOURCE_CODE = "psxterminal"
_PANEL = 'id="panel-financials"'
_YEAR = re.compile(r"^FY(\d{4})$")
_AMOUNT = re.compile(r"^(-?)(\d+(?:\.(\d+))?)([KMBT]?)$")
_SCALES = {"": 1, "K": 10**3, "M": 10**6, "B": 10**9, "T": 10**12}

_EQUITY_NOTE = "The source's total equity includes non-controlling (minority) interest."

# table index -> (period kind, {row label: (concept, unit, note)})
_Rows = dict[str, tuple[str | None, FactUnit, str | None]]
_TABLES: tuple[tuple[PeriodKind, _Rows], ...] = (
    (
        PeriodKind.DURATION,
        {
            "Total Revenue": ("revenue", FactUnit.MONETARY, None),
            "Cost of Goods Sold": ("cost_of_sales", FactUnit.MONETARY, None),
            "Gross Profit": ("gross_profit", FactUnit.MONETARY, None),
            "Pre-Tax Income": ("profit_before_tax", FactUnit.MONETARY, None),
            "Income Tax": ("income_tax_expense", FactUnit.MONETARY, None),
            "EPS (Basic)": ("eps_basic", FactUnit.MONETARY_PER_SHARE, None),
            "EPS (Diluted)": ("eps_diluted", FactUnit.MONETARY_PER_SHARE, None),
            # After minority interest: not FFC's profit after tax.
            "Net Income": (None, FactUnit.MONETARY, None),
        },
    ),
    (
        PeriodKind.INSTANT,
        {
            "Total Current Assets": ("total_current_assets", FactUnit.MONETARY, None),
            "Total Non-Current Assets": ("total_non_current_assets", FactUnit.MONETARY, None),
            "Total Assets": ("total_assets", FactUnit.MONETARY, None),
            "Total Current Liabilities": ("total_current_liabilities", FactUnit.MONETARY, None),
            "Total Non-Current Liabilities": (
                "total_non_current_liabilities",
                FactUnit.MONETARY,
                None,
            ),
            "Total Liabilities": ("total_liabilities", FactUnit.MONETARY, None),
            "Minority Interest": ("non_controlling_interest", FactUnit.MONETARY, None),
            "Total Equity": ("total_equity", FactUnit.MONETARY, _EQUITY_NOTE),
            "Total Liabilities & Equity": (
                "total_equity_and_liabilities",
                FactUnit.MONETARY,
                None,
            ),
        },
    ),
    (
        PeriodKind.DURATION,
        {
            "Cash from Operations": ("net_cash_from_operating_activities", FactUnit.MONETARY, None),
            "Cash from Investing": ("net_cash_from_investing_activities", FactUnit.MONETARY, None),
            "Cash from Financing": ("net_cash_from_financing_activities", FactUnit.MONETARY, None),
            "Capital Expenditures": ("capital_expenditure", FactUnit.MONETARY, None),
            "Dividends Paid": ("dividends_paid", FactUnit.MONETARY, None),
        },
    ),
)


class _Tables(HTMLParser):
    """Rows of cell texts for every table in the parsed HTML."""

    def __init__(self) -> None:
        super().__init__()
        self.tables: list[list[list[str]]] = []
        self._cell: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "table":
            self.tables.append([])
        elif tag == "tr" and self.tables:
            self.tables[-1].append([])
        elif tag in ("td", "th") and self.tables and self.tables[-1]:
            self._cell = []

    def handle_endtag(self, tag: str) -> None:
        if tag in ("td", "th") and self._cell is not None:
            self.tables[-1][-1].append(" ".join("".join(self._cell).split()))
            self._cell = None

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell.append(data)


def _panel(html: str) -> str:
    start = html.find(_PANEL)
    if start < 0:
        raise ExternalDataError("psxterminal: the page has no financials panel")
    end = html.find('id="panel-', start + len(_PANEL))
    return html[start : end if end > 0 else len(html)]


def _amount(text: str) -> tuple[Decimal, Decimal] | None:
    """(value, precision) of "483.81B"; ``None`` for blanks and percentages."""
    match = _AMOUNT.match(text.replace(",", ""))
    if match is None:
        return None
    sign, number, decimals, suffix = match.groups()
    scale = Decimal(_SCALES[suffix])
    try:
        value = Decimal(sign + number) * scale
    except InvalidOperation:
        return None
    return value, scale / Decimal(10) ** len(decimals or "")


def parse_page(html: str) -> list[ReportedValue]:
    """Every value of the three statement tables. Raises ``ExternalDataError``."""
    parser = _Tables()
    parser.feed(_panel(html))
    tables = [t for t in parser.tables if t]
    if len(tables) < len(_TABLES):
        raise ExternalDataError(
            f"psxterminal: expected {len(_TABLES)} statement tables, found {len(tables)}"
        )
    values: list[ReportedValue] = []
    for rows, (kind, mapping) in zip(tables, _TABLES, strict=False):
        header = rows[0]
        years = [(index, _YEAR.match(cell)) for index, cell in enumerate(header)]
        columns = [(index, int(m.group(1))) for index, m in years if m]
        if not columns:
            raise ExternalDataError("psxterminal: a statement table has no fiscal-year columns")
        for row in rows[1:]:
            if not row or not row[0]:
                continue
            label = row[0]
            default_unit = (
                FactUnit.MONETARY_PER_SHARE if "Per Share" in label else FactUnit.MONETARY
            )
            concept, unit, note = mapping.get(label, (None, default_unit, None))
            for index, year in columns:
                parsed = _amount(row[index]) if index < len(row) else None
                if parsed is None:
                    continue
                value, precision = parsed
                values.append(
                    ReportedValue(
                        field=label,
                        label=label,
                        concept=concept,
                        kind=kind,
                        fiscal_year=year,
                        fiscal_period="FY",
                        value=value,
                        unit=unit,
                        precision=precision,
                        note=note,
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
    url = f"{base_url.rstrip('/')}/financials/{symbol}"
    response = http.get(
        url,
        accept="text/html",
        timeout_seconds=timeout_seconds,
        retries=retries,
        error=ExternalDataError,
        source_name="psxterminal",
        transport=transport,
    )
    return SourcePage(
        source_code=SOURCE_CODE,
        symbol=symbol,
        url=str(response.url),
        retrieved_at=datetime.now(UTC),
        values=tuple(parse_page(response.text)),
    )
