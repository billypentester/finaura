"""Adapter for tickeranalysts.com company pages.

The page ``/stocks/{SYMBOL}`` embeds the company's statements as JSON in the
React Server Components payload (``self.__next_f.push``). Only that page is
fetched; the site's ``/api/`` paths are disallowed by its robots.txt.

Income-statement and balance-sheet amounts are in rupees rounded to the
nearest million; cash-flow amounts are in millions. Quarters are discrete
(Q4 is the fourth quarter, not the year). Figures are as originally reported,
so restated comparatives in later company reports can differ.
"""

import json
import re
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import httpx

from finura.financials.enums import FactUnit
from finura.observations.periods import QUARTERS
from finura.observations.types import ExternalDataError, PeriodKind, ReportedValue, SourcePage
from finura.sources import http
from finura.sources.sarmaaya import validate_symbol

SOURCE_CODE = "tickeranalysts"
_PUSH = re.compile(r'self\.__next_f\.push\(\[1,("(?:[^"\\]|\\.)*")\]\)')
_MILLION = Decimal(1_000_000)
_CENT = Decimal("0.01")

_EQUITY_NOTE = (
    "The source's total equity includes non-controlling interest and reserves a company "
    "may print outside its equity subtotal (FFC: share in revaluation reserve of associates)."
)
_CASH_NOTE = "Matches cash and bank balances on FFC's statement (not cash and cash equivalents)."

# dataset -> (period kind, scale of the amounts, {field: (label, concept, unit, note)})
_Mapping = dict[str, tuple[str, str | None, FactUnit, str | None]]
_DATASETS: dict[str, tuple[PeriodKind, Decimal, _Mapping]] = {
    "incomeStatements": (
        PeriodKind.DURATION,
        Decimal(1),
        {
            "revenue": ("Revenue", "revenue", FactUnit.MONETARY, None),
            "cost_of_sales": ("Cost of sales", "cost_of_sales", FactUnit.MONETARY, None),
            "gross_profit": ("Gross profit", "gross_profit", FactUnit.MONETARY, None),
            "profit_before_tax": (
                "Profit before tax",
                "profit_before_tax",
                FactUnit.MONETARY,
                None,
            ),
            "taxation": ("Taxation", "income_tax_expense", FactUnit.MONETARY, None),
            "profit_after_tax": ("Profit after tax", "profit_after_tax", FactUnit.MONETARY, None),
            "financial_charges": ("Financial charges", "finance_costs", FactUnit.MONETARY, None),
            "eps_basic": ("EPS (basic)", "eps_basic", FactUnit.MONETARY_PER_SHARE, None),
            "eps_diluted": ("EPS (diluted)", "eps_diluted", FactUnit.MONETARY_PER_SHARE, None),
            "dps": ("Dividend per share", None, FactUnit.MONETARY_PER_SHARE, None),
            "operating_profit": ("Operating profit", None, FactUnit.MONETARY, None),
            "ebitda": ("EBITDA", None, FactUnit.MONETARY, None),
        },
    ),
    "balanceSheets": (
        PeriodKind.INSTANT,
        Decimal(1),
        {
            "total_assets": ("Total assets", "total_assets", FactUnit.MONETARY, None),
            "total_equity": ("Total equity", "total_equity", FactUnit.MONETARY, _EQUITY_NOTE),
            "total_liabilities": (
                "Total liabilities",
                "total_liabilities",
                FactUnit.MONETARY,
                None,
            ),
            "current_assets": ("Current assets", "total_current_assets", FactUnit.MONETARY, None),
            "current_liabilities": (
                "Current liabilities",
                "total_current_liabilities",
                FactUnit.MONETARY,
                None,
            ),
            "cash_and_equivalents": (
                "Cash and equivalents",
                "cash_and_bank_balances",
                FactUnit.MONETARY,
                _CASH_NOTE,
            ),
            "trade_receivables": ("Trade receivables", "trade_debts", FactUnit.MONETARY, None),
            "short_term_debt": (
                "Short-term debt",
                "short_term_borrowings",
                FactUnit.MONETARY,
                None,
            ),
            # Kept, but not mapped: FFC's "inventory" is stores and spares, and
            # "long-term debt" includes lease liabilities.
            "inventory": ("Inventory", None, FactUnit.MONETARY, None),
            "long_term_debt": ("Long-term debt", None, FactUnit.MONETARY, None),
        },
    ),
    "cashFlows": (
        PeriodKind.DURATION,
        _MILLION,
        {
            "cash_from_operations": (
                "Cash from operations",
                "net_cash_from_operating_activities",
                FactUnit.MONETARY,
                None,
            ),
            "cash_from_investing": (
                "Cash from investing",
                "net_cash_from_investing_activities",
                FactUnit.MONETARY,
                None,
            ),
            "cash_from_financing": (
                "Cash from financing",
                "net_cash_from_financing_activities",
                FactUnit.MONETARY,
                None,
            ),
            "capital_expenditure": (
                "Capital expenditure",
                "capital_expenditure",
                FactUnit.MONETARY,
                None,
            ),
        },
    ),
}


def _flight(html: str) -> str:
    chunks = _PUSH.findall(html)
    if not chunks:
        raise ExternalDataError("tickeranalysts: the page has no embedded data")
    try:
        return "".join(json.loads(chunk) for chunk in chunks)
    except ValueError as exc:
        raise ExternalDataError("tickeranalysts: the embedded data is not valid") from exc


def _dataset(flight: str, name: str) -> list[dict[str, Any]]:
    match = re.search(rf'"{name}":\[\{{', flight)
    if match is None:
        return []
    try:
        records, _ = json.JSONDecoder(parse_float=Decimal).raw_decode(flight, match.end() - 2)
    except ValueError as exc:
        raise ExternalDataError(f"tickeranalysts: '{name}' is not valid JSON") from exc
    if not isinstance(records, list) or not all(isinstance(r, dict) for r in records):
        raise ExternalDataError(f"tickeranalysts: '{name}' is not a list of records")
    return records


def _amount(value: object) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int | Decimal):
        return Decimal(value)
    raise ExternalDataError(f"tickeranalysts: {value!r} is not a number")


def parse_page(html: str, symbol: str) -> list[ReportedValue]:
    """Every mapped and unmapped value on the page. Raises ``ExternalDataError``."""
    flight = _flight(html)
    values: list[ReportedValue] = []
    found = False
    for dataset, (kind, scale, fields) in _DATASETS.items():
        records = _dataset(flight, dataset)
        found = found or bool(records)
        for record in records:
            if str(record.get("company_id", symbol)).upper() != symbol:
                raise ExternalDataError(f"tickeranalysts: '{dataset}' contains another company")
            year, period = record.get("fiscal_year"), record.get("fiscal_period")
            if not isinstance(year, int) or (period != "FY" and period not in QUARTERS):
                raise ExternalDataError(
                    f"tickeranalysts: '{dataset}' has an unknown period {year!r} {period!r}"
                )
            for name, (label, concept, unit, note) in fields.items():
                amount = _amount(record.get(name))
                if amount is None:
                    continue
                per_share = unit is FactUnit.MONETARY_PER_SHARE
                values.append(
                    ReportedValue(
                        field=f"{dataset}.{name}",
                        label=label,
                        concept=concept,
                        kind=kind,
                        fiscal_year=year,
                        fiscal_period=str(period),
                        value=amount if per_share else amount * scale,
                        unit=unit,
                        precision=_CENT if per_share else _MILLION,
                        note=note,
                    )
                )
    if not found:
        raise ExternalDataError("tickeranalysts: the page has no financial statements")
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
    url = f"{base_url.rstrip('/')}/stocks/{symbol}"
    response = http.get(
        url,
        accept="text/html",
        timeout_seconds=timeout_seconds,
        retries=retries,
        error=ExternalDataError,
        source_name="tickeranalysts",
        transport=transport,
    )
    return SourcePage(
        source_code=SOURCE_CODE,
        symbol=symbol,
        url=str(response.url),
        retrieved_at=datetime.now(UTC),
        values=tuple(parse_page(response.text, symbol)),
    )
