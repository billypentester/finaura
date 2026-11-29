"""Valuation at past fiscal year ends: the company's own range, for context.

Each year is valued by the same engine as today's multiples (``engine.value``)
as at the fiscal year's end, with the last final close on or before it as that
day's price (the year can end on a holiday). So it uses that year's own EPS,
the balance sheet at its end, and the trailing year's dividends. Nothing is
stored; it is worked out on read.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal

from finura.calculations.engine import FactSet
from finura.dividends.analysis import FiscalYear, fiscal_year
from finura.valuation.engine import DividendInput, PriceInput, ValuationResult, value

HISTORY_YEARS = 5
KEYS = ("pe_last_fiscal_year", "price_to_book", "dividend_yield_trailing")
MAX_PRICE_GAP = timedelta(days=10)
"""A year-end close older than this (e.g. before the price history starts) is not used."""


@dataclass(frozen=True)
class YearEndValuation:
    year: FiscalYear
    price: PriceInput
    """The close used, with its own trading day."""
    results: list[ValuationResult]
    """The multiples in ``KEYS``, in that order."""


def _close_by(prices: Sequence[PriceInput], day: date) -> PriceInput | None:
    """The last close on or before ``day``, if it is recent enough to stand for it."""
    earlier = [p for p in prices if p.trade_date <= day]
    if not earlier:
        return None
    close = max(earlier, key=lambda p: p.trade_date)
    return close if day - close.trade_date <= MAX_PRICE_GAP else None


def valuation_history(
    facts: FactSet,
    *,
    prices: Sequence[PriceInput],
    dividends: tuple[DividendInput, ...],
    face_value: Decimal | None,
    fiscal_year_end_month: int,
    before: date,
    years: int = HISTORY_YEARS,
) -> list[YearEndValuation]:
    """The last ``years`` fiscal years ending before ``before``, newest first.

    Years without a close near their end are left out; a multiple that cannot
    be worked out is kept as blocked, with its reason.
    """
    latest = fiscal_year(before.year, fiscal_year_end_month)
    if latest.end >= before:
        latest = fiscal_year(before.year - 1, fiscal_year_end_month)
    history: list[YearEndValuation] = []
    for offset in range(years):
        year = fiscal_year(int(latest.label[2:]) - offset, fiscal_year_end_month)
        price = _close_by(prices, year.end)
        if price is None:
            continue
        results = {
            result.key: result
            for result in value(
                facts,
                price=replace(price, trade_date=year.end),
                dividends=dividends,
                face_value=face_value,
                fiscal_year_end_month=fiscal_year_end_month,
            )
        }
        history.append(YearEndValuation(year, price, [results[key] for key in KEYS]))
    return history
