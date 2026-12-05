"""Adapter for pyPSX's yearly financial statements (``GET /v1/fundamentals/{symbol}``).

pyPSX is a broker-style trading API; its market data needs an API key pair,
and a free paper-trading key (``PK_...`` on ``paper-api.pypsx.com``) is
enough. The key travels in two headers and is never logged. The terms forbid
reselling or redistributing bulk market data.

Each row is ``{statement, item, year, value}``: balance sheet, income
statement, cash flow, equity and ratios, one fiscal year per row (labelled by
the year it ends in), from 2003 for some companies. Amounts are in rupees and
are whole thousands, so a figure's precision is PKR 1,000. Costs are positive
and are negated to the sign company statements use. Zeros and nulls mean "not
reported" and are skipped; ratios are not read.

The figures are the companies' own (unconsolidated) statements, but the API
does not say so; the scope is left to the evidence (``observations.service``).
Only items found equal to the statements are mapped (checked 2026-12-05
against verified facts and scstrade for FFC, EFERT, OGDC, MARI and PPL); the
rest are kept unmapped. Capital expenditure (MARI FY2025 16.6bn against 48.2bn
in its statements), profit before tax and tax (OGDC FY2026 differs by 21.6m),
current and total liabilities (MARI FY2022), share capital (PPL's leaves out
its preference shares) and gross profit stay unmapped.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation

import httpx

from finura.financials.enums import FactUnit
from finura.observations.types import ExternalDataError, PeriodKind, ReportedValue, SourcePage
from finura.sources import http
from finura.sources.sarmaaya import validate_symbol

SOURCE_CODE = "pypsx"
MAX_PAGES = 20
"""A company's statements fit in one page; this only stops a cursor that never ends."""

_THOUSAND = Decimal(1000)
_CENT = Decimal("0.01")


@dataclass(frozen=True)
class _Row:
    concept: str | None
    sign: int = 1
    unit: FactUnit = FactUnit.MONETARY


# (statement, item as printed) -> what it reports.
_ROWS: dict[tuple[str, str], _Row] = {
    ("income_statement", "Sales"): _Row("revenue"),
    ("income_statement", "PAT"): _Row("profit_after_tax"),
    ("income_statement", "Financial Charges"): _Row("finance_costs", -1),
    ("income_statement", "COGS"): _Row(None, -1),
    ("income_statement", "Gross Profit"): _Row(None),
    ("income_statement", "EBT"): _Row(None),
    ("income_statement", "Tax"): _Row(None, -1),
    ("income_statement", "EBITDA"): _Row(None),
    ("income_statement", "EPS"): _Row(None, unit=FactUnit.MONETARY_PER_SHARE),
    ("balance_sheet", "Cash in Hand and Bank"): _Row("cash_and_bank_balances"),
    ("balance_sheet", "Total Assets"): _Row("total_assets"),
    ("balance_sheet", "Shareholder Equity"): _Row("total_equity"),
    ("balance_sheet", "Trade Debts"): _Row("trade_debts"),
    ("balance_sheet", "Trades Payables"): _Row("trade_and_other_payables"),
    ("balance_sheet", "Stock in Trade"): _Row("stock_in_trade"),
    ("balance_sheet", "Stores and Spares"): _Row("stores_spares_and_loose_tools"),
    ("balance_sheet", "Current Assets"): _Row(None),
    ("balance_sheet", "Total Current Liabilities"): _Row(None),
    ("balance_sheet", "Total Liabilities"): _Row(None),
    ("balance_sheet", "Paid Up Capital"): _Row(None),
    ("balance_sheet", "Number of Shares"): _Row(None, unit=FactUnit.SHARES),
    ("cash_flow", "Operating Cash Flow"): _Row("net_cash_from_operating_activities"),
    ("cash_flow", "Cash Flow from Financing"): _Row("net_cash_from_financing_activities"),
    ("cash_flow", "Cashflow from Investing"): _Row(None),
    ("cash_flow", "Captial Expenditure"): _Row(None, -1),  # the source's spelling
    ("equity", "Annual Dividend per Share"): _Row(None, unit=FactUnit.MONETARY_PER_SHARE),
}
_KINDS = {
    "balance_sheet": PeriodKind.INSTANT,
    "income_statement": PeriodKind.DURATION,
    "cash_flow": PeriodKind.DURATION,
    "equity": PeriodKind.DURATION,
}
_PRECISION = {FactUnit.MONETARY: _THOUSAND, FactUnit.MONETARY_PER_SHARE: _CENT}


def _rows(payload: object) -> tuple[list[dict[str, object]], str | None]:
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, list) or not all(isinstance(row, dict) for row in data):
        raise ExternalDataError("pyPSX: the answer is not a list of statement rows")
    cursor = payload.get("next_cursor") if isinstance(payload, dict) else None
    return data, cursor if isinstance(cursor, str) and cursor else None


def parse_rows(rows: list[dict[str, object]]) -> list[ReportedValue]:
    """The mapped and kept items. Raises ``ExternalDataError``."""
    values: list[ReportedValue] = []
    for record in rows:
        statement, item, year = record.get("statement"), record.get("item"), record.get("year")
        if not isinstance(statement, str) or not isinstance(item, str):
            raise ExternalDataError("pyPSX: a row has no statement or item")
        row = _ROWS.get((statement, item))
        if row is None or record.get("value") in (None, 0):
            continue
        if not isinstance(year, str) or not year.isdigit():
            raise ExternalDataError(f"pyPSX: '{item}' has a year that is not a year")
        try:
            amount = Decimal(str(record["value"]))
        except InvalidOperation as exc:
            raise ExternalDataError(f"pyPSX: '{item}' has a value that is not a number") from exc
        values.append(
            ReportedValue(
                field=f"{statement}.{item}",
                label=item,
                concept=row.concept,
                kind=_KINDS[statement],
                fiscal_year=int(year),
                fiscal_period="FY",
                value=row.sign * amount,
                unit=row.unit,
                precision=_PRECISION.get(row.unit, Decimal(1)),
                note=None,
            )
        )
    return values


def fetch_page(
    symbol: str,
    *,
    base_url: str,
    key_id: str,
    secret_key: str,
    timeout_seconds: float,
    retries: int,
    transport: httpx.BaseTransport | None = None,
) -> SourcePage:
    symbol = validate_symbol(symbol)
    url = f"{base_url.rstrip('/')}/v1/fundamentals/{symbol}"
    headers = {"PYPSX-API-KEY-ID": key_id, "PYPSX-API-SECRET-KEY": secret_key}
    rows: list[dict[str, object]] = []
    cursor: str | None = None
    with http.client(
        accept="application/json", timeout_seconds=timeout_seconds, transport=transport
    ) as session:
        for _ in range(MAX_PAGES):
            response = http.send(
                session,
                "GET",
                url,
                params={"cursor": cursor} if cursor else None,
                headers=headers,
                retries=retries,
                error=ExternalDataError,
                source_name="pyPSX",
            )
            try:
                payload = response.json()
            except ValueError as exc:
                raise ExternalDataError("pyPSX: the answer is not JSON") from exc
            page_rows, cursor = _rows(payload)
            rows += page_rows
            if cursor is None:
                break
        else:
            raise ExternalDataError("pyPSX: the statements did not end after many pages")
    values = parse_rows(rows)
    if not values:
        raise ExternalDataError("pyPSX: there are no financial statements for this symbol")
    return SourcePage(
        source_code=SOURCE_CODE,
        symbol=symbol,
        url=url,
        retrieved_at=datetime.now(UTC),
        values=tuple(values),
    )
