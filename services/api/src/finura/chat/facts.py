"""The fact sheet: the company brief as compact text a small local model can read.

Only the brief's own figures appear, rounded for reading: amounts in PKR
millions, per-share values and multiples to two decimals, ratios as
percentages. The statements keep their subtotals, totals and a few key lines,
for the most recent columns only: a 4B model on a CPU reads about 50 tokens a
second, and much slower when the machine is busy, so the sheet stays near
2,000 tokens.
"""

from decimal import Decimal

from finura.briefs.schemas import (
    BriefLine,
    BriefMetric,
    BriefStatement,
    BriefValuationItem,
    BriefValue,
    CompanyBriefRead,
    ValueBasis,
)
from finura.calculations.definitions import MetricUnit
from finura.calculations.engine import MetricStatus
from finura.dividends.analysis import Attribution
from finura.dividends.schemas import DividendAnalysisRead
from finura.financials.enums import FactUnit
from finura.financials.fiscal import Frequency
from finura.financials.statements import Emphasis, StatementKind

NO_INTRINSIC_VALUE = (
    "Intrinsic value per share: none yet. Finura calculates it with a discounted cash flow "
    "and a dividend discount model (bear, base and bull cases) once the owner enters the "
    "assumptions (cost of equity, growth, terminal growth, payout ratio) on the company's "
    "Valuation tab; none are entered for this company."
)
PEER_KEYS = ("pe_trailing", "price_to_book", "dividend_yield_trailing", "ev_to_ebitda")
# Today's multiple, the same multiple at past fiscal year ends, and its name.
Compared = tuple[str, str, str]
COMPARED: tuple[Compared, ...] = (
    ("pe_trailing", "pe_last_fiscal_year", "P/E (trailing twelve months)"),
    ("price_to_book", "price_to_book", "Price to book"),
    ("dividend_yield_trailing", "dividend_yield_trailing", "Dividend yield (trailing)"),
)
THIRD_PARTY = "[3p]"
PROVISIONAL = "[prov]"
MILLION = Decimal(1_000_000)
# Most recent columns kept per statement and frequency.
COLUMNS = {
    (StatementKind.INCOME_STATEMENT, Frequency.ANNUAL): 5,
    (StatementKind.INCOME_STATEMENT, Frequency.QUARTERLY): 4,
    (StatementKind.BALANCE_SHEET, Frequency.ANNUAL): 2,
    (StatementKind.BALANCE_SHEET, Frequency.QUARTERLY): 1,
    (StatementKind.CASH_FLOW, Frequency.ANNUAL): 5,
    (StatementKind.CASH_FLOW, Frequency.QUARTERLY): 1,
}
# Line items kept besides subtotals and totals.
KEY_ITEMS = frozenset(
    {
        "revenue",
        "finance_costs",
        "eps_basic",
        "cash_and_bank_balances",
        "short_term_investments",
        "long_term_borrowings",
        "short_term_borrowings",
        "capital_expenditure",
        "dividends_paid",
    }
)


def _fixed(value: Decimal, places: int) -> str:
    return f"{value:,.{places}f}"


def amount(value: Decimal, unit: FactUnit) -> str:
    """A statement figure as the sheet writes it."""
    if unit is FactUnit.MONETARY:
        return _fixed(value / MILLION, 1)
    if unit is FactUnit.SHARES:
        return f"{_fixed(value / MILLION, 1)}m shares"
    if unit is FactUnit.PERCENT:
        return f"{_fixed(value, 2)}%"
    return _fixed(value, 2)


def metric(value: Decimal, unit: MetricUnit) -> str:
    if unit is MetricUnit.RATIO:
        return f"{_fixed(value * 100, 2)}%"
    if unit is MetricUnit.TIMES:
        return f"{_fixed(value, 2)}x"
    return f"PKR {_fixed(value / MILLION, 1)}m"


def _cell(column: str, value: BriefValue) -> str:
    mark = f" {THIRD_PARTY}" if value.basis is ValueBasis.THIRD_PARTY else ""
    return f"{column} {amount(value.value, value.unit)}{mark}"


def _line(line: BriefLine, columns: list[str], count: int) -> str | None:
    if line.emphasis is Emphasis.ITEM and line.key not in KEY_ITEMS:
        return None
    cells = [
        _cell(column, value)
        for column, value in zip(columns[:count], line.values[:count], strict=False)
        if value is not None
    ]
    return f"{line.label}: {'; '.join(cells)}" if cells else None


def _statement(statement: BriefStatement) -> list[str]:
    count = COLUMNS.get((statement.statement, statement.frequency), 2)
    columns = [column.label for column in statement.columns]
    lines = [text for line in statement.lines if (text := _line(line, columns, count))]
    if not lines:
        return []
    return [f"{statement.title}, {statement.frequency.value} (PKR m unless stated)", *lines]


def _metric(item: BriefMetric) -> str:
    mark = f" {PROVISIONAL}" if item.provisional else ""
    return f"- {item.name} ({item.period_label}): {metric(item.value, item.unit)}{mark}"


def _dividends(analysis: DividendAnalysisRead) -> list[str]:
    lines = ["Dividends per fiscal year (third-party dividend records)"]
    for year in analysis.years:
        if year.dividend_per_share is None:
            lines.append(f"- {year.fiscal_year}: not matched to the source's total")
            continue
        parts = [f"PKR {_fixed(year.dividend_per_share, 2)} per share"]
        if year.payout_ratio is not None:
            parts.append(f"payout {metric(year.payout_ratio, MetricUnit.RATIO)}")
        if year.dividend_cover is not None:
            parts.append(f"cover {metric(year.dividend_cover, MetricUnit.TIMES)}")
        state = " (year not complete)" if year.attribution is Attribution.UNCONFIRMED else ""
        lines.append(f"- {year.fiscal_year}{state}: {', '.join(parts)}")
    summary = analysis.summary
    if summary.dividend_yield is not None:
        lines.append(
            f"- Yield on {summary.latest_fiscal_year}'s dividends: "
            f"{metric(summary.dividend_yield, MetricUnit.RATIO)}"
        )
    lines.append(
        f"- Paid in {summary.years_paid} of {summary.years_covered} fiscal years; "
        f"{summary.consecutive_years} consecutive; {summary.cuts} cut(s)"
    )
    if summary.growth_rate is not None:
        lines.append(
            f"- Dividend growth: {metric(summary.growth_rate, MetricUnit.RATIO)} a year "
            f"from {summary.growth_from} to {summary.growth_to}"
        )
    return lines


def _valuation(brief: CompanyBriefRead) -> list[str]:
    lines: list[str] = []
    if brief.valuation is not None:
        lines.append(f"Valuation at the close of {brief.valuation.price_date}")
        for item in brief.valuation.items:
            if item.status is MetricStatus.COMPUTED and item.value is not None:
                mark = f" {PROVISIONAL}" if item.provisional else ""
                lines.append(f"- {item.name}: {metric(item.value, item.unit)}{mark}")
            else:
                lines.append(f"- {item.name}: not available ({item.reason or item.status.value})")
    models = brief.valuation_models
    if models is None:
        lines.append(NO_INTRINSIC_VALUE)
    else:
        price = f"PKR {_fixed(models.price, 2)}"
        lines.append(
            f"Intrinsic value per share, calculated by Finura at the close of {models.price_date} "
            f"({price}). Assumptions: {models.note or 'entered by the owner'}"
        )
        for value in models.items:
            label = f"{value.name}, {value.scenario.value} case"
            if value.value_per_share is None:
                lines.append(f"- {label}: not available ({value.reason or value.status.value})")
                continue
            mark = f" {PROVISIONAL}" if value.provisional else ""
            versus = ""
            if value.difference_to_price is not None:
                side = "above" if value.difference_to_price >= 0 else "below"
                gap = metric(abs(value.difference_to_price), MetricUnit.RATIO)
                versus = f", {gap} {side} the price"
            lines.append(f"- {label}: PKR {_fixed(value.value_per_share, 2)}{versus}{mark}")
    return lines


def _item(item: BriefValuationItem) -> str:
    if item.status is not MetricStatus.COMPUTED or item.value is None:
        return f"{item.name} not available"
    mark = f" {PROVISIONAL}" if item.provisional else ""
    return f"{item.name} {metric(item.value, item.unit)}{mark}"


def _history(brief: CompanyBriefRead) -> list[str]:
    if not brief.valuation_history:
        return []
    lines = [f"{brief.company.symbol}'s own valuation at past fiscal year ends"]
    for year in brief.valuation_history:
        items = "; ".join(_item(item) for item in year.items)
        close = f"close of {year.price_date}, PKR {_fixed(year.price, 2)}"
        lines.append(f"- {year.fiscal_year} ({close}): {items}")
    return lines


def _peers(brief: CompanyBriefRead) -> list[str]:
    if not brief.peers:
        return []
    lines = [f"Sector peers ({brief.company.sector_name}), latest valuation runs"]
    for peer in brief.peers:
        if peer.valuation is None:
            lines.append(f"- {peer.symbol}: no valuation run")
            continue
        items = "; ".join(_item(item) for item in peer.valuation.items if item.key in PEER_KEYS)
        stale = "" if peer.valuation.latest_is_current else ", run out of date"
        lines.append(
            f"- {peer.symbol} ({peer.statement_scope.value}, close of "
            f"{peer.valuation.price_date}{stale}): {items}"
        )
    return lines


def _computed(item: BriefValuationItem | None) -> Decimal | None:
    if item is None or item.status is not MetricStatus.COMPUTED:
        return None
    return item.value


def _rank(position: int, count: int) -> str:
    if position == 1:
        return f"the lowest of {count}"
    if position == count:
        return f"the highest of {count}"
    suffix = {2: "nd", 3: "rd"}.get(position, "th")
    return f"the {position}{suffix} lowest of {count}"


def _comparison(brief: CompanyBriefRead, compared: Compared) -> str | None:
    current_key, history_key, label = compared
    items = {item.key: item for item in brief.valuation.items} if brief.valuation else {}
    current = items.get(current_key)
    now = _computed(current)
    if current is None or now is None:
        return None
    parts = [f"{label}: {metric(now, current.unit)} now"]
    history = [
        (year.fiscal_year, value)
        for year in brief.valuation_history
        for item in year.items
        if item.key == history_key and (value := _computed(item)) is not None
    ]
    if history:
        values = [value for _, value in history]
        below = sum(value < now for value in values)
        first, last = history[-1][0], history[0][0]
        years = first if first == last else f"{first} to {last}"
        low, high = metric(min(values), current.unit), metric(max(values), current.unit)
        span = low if low == high else f"{low} to {high}"
        parts.append(
            f"own past fiscal year ends ({years}) {span}, now above {below} of those {len(values)}"
        )
    peers = [
        (peer.symbol, value)
        for peer in brief.peers
        if peer.valuation is not None
        for item in peer.valuation.items
        if item.key == current_key and (value := _computed(item)) is not None
    ]
    if peers:
        everyone = sorted([*(value for _, value in peers), now])
        parts.append(f"{_rank(everyone.index(now) + 1, len(everyone))} with its sector peers")
    return "- " + "; ".join(parts)


def _comparisons(brief: CompanyBriefRead) -> list[str]:
    lines = [line for compared in COMPARED if (line := _comparison(brief, compared))]
    if not lines:
        return []
    return [
        "Comparison worked out by Finura (provisional where the figures above are)",
        *lines,
    ]


def fact_sheet(brief: CompanyBriefRead) -> str:
    company = brief.company
    lines = [
        f"{company.symbol}: {company.name}. Sector: {company.sector_name}. "
        f"Fiscal year ends in month {company.fiscal_year_end_month}. "
        f"Statements: {brief.statement_scope.value}. Currency: {brief.currency}.",
        f"{THIRD_PARTY} = a third-party (vendor) figure, not verified from the company's reports. "
        f"{PROVISIONAL} = calculated with third-party figures.",
        "",
    ]
    if brief.price is not None:
        lines.append(
            f"Share price: PKR {_fixed(brief.price.price, 2)} (close of {brief.price.trade_date})"
        )
    else:
        lines.append("Share price: none stored")
    for section in (_valuation(brief), _peers(brief), _history(brief), _comparisons(brief)):
        if section:
            lines += ["", *section]
    if brief.metrics is not None:
        lines += ["", "Latest metrics", *(_metric(item) for item in brief.metrics.items)]
    for statement in brief.statements:
        if rendered := _statement(statement):
            lines += ["", *rendered]
    if brief.dividend_analysis is not None:
        lines += ["", *_dividends(brief.dividend_analysis)]
    if brief.caveats:
        lines += ["", "Caveats", *(f"- {caveat.message}" for caveat in brief.caveats)]
    return "\n".join(lines)
