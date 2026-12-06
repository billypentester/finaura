"""Deterministic valuation multiples at one share price.

Pure functions over a price, the inputs the metric engine resolves (verified
facts, or third-party figures standing in for missing ones) and third-party
dividends. Nothing is estimated: a multiple whose inputs are missing or not
meaningful is reported as blocked with the reason. A multiple that uses any
third-party input (a vendor figure or a dividend) is provisional.
"""

import calendar
import hashlib
import uuid
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_EVEN, Decimal, localcontext

from finura.calculations.definitions import METRICS, MetricUnit
from finura.calculations.engine import (
    FactSet,
    InputUsed,
    MetricStatus,
    PeriodKey,
    UnresolvedInput,
    input_fingerprint,
)
from finura.financials.enums import PeriodType

VALUATION_VERSION = "val-0.2.0"
"""Bump whenever a formula or rule changes, so stored results stay attributable."""

RATIO_PLACES = Decimal("1e-10")
EPS_CONCEPTS = ("eps_basic", "eps_basic_and_diluted")
"""Tried in this order; reports print one or the other."""
TRAILING_DIVIDEND_DAYS = 365
NET_DEBT = next(m for m in METRICS if m.key == "net_debt").numerator
"""Gross borrowings less cash and bank balances, as the metric engine defines net debt."""
EBITDA = (
    (1, "profit_before_tax"),
    (-1, "finance_costs"),
    (1, "depreciation"),
    (1, "amortisation"),
)
"""Finance costs are printed negative; depreciation and amortisation positive (added back)."""


@dataclass(frozen=True)
class PriceInput:
    price_id: uuid.UUID
    trade_date: date
    price: Decimal
    currency: str
    source: str


@dataclass(frozen=True)
class DividendInput:
    """A dividend usable for yields: dated, and not a likely duplicate."""

    event_id: uuid.UUID
    ex_date: date
    dividend_per_share: Decimal
    source: str


@dataclass(frozen=True)
class ValuationResult:
    key: str
    name: str
    unit: MetricUnit
    formula: str
    status: MetricStatus
    period: PeriodKey | None = None
    """The period of the financial inputs (the price date is the run's)."""
    value: Decimal | None = None
    reason_code: str | None = None
    reason: str | None = None
    inputs: tuple[InputUsed, ...] = ()
    dividends: tuple[DividendInput, ...] = ()

    @property
    def provisional(self) -> bool:
        """Computed with a third-party figure or third-party dividends."""
        return self.status is MetricStatus.COMPUTED and (
            bool(self.dividends) or any(i.third_party for i in self.inputs)
        )


@dataclass(frozen=True)
class _Definition:
    key: str
    name: str
    unit: MetricUnit
    formula: str


PE_TRAILING = _Definition(
    "pe_trailing", "P/E (trailing twelve months)", MetricUnit.TIMES, "price / EPS (last 12 months)"
)
PE_ANNUAL = _Definition(
    "pe_last_fiscal_year", "P/E (last fiscal year)", MetricUnit.TIMES, "price / EPS (fiscal year)"
)
PB = _Definition(
    "price_to_book",
    "Price to book",
    MetricUnit.TIMES,
    "price / (total_equity / (share_capital / face value))",
)
MARKET_CAP = _Definition(
    "market_capitalisation",
    "Market capitalisation",
    MetricUnit.MONETARY,
    "price * share_capital / face value",
)
DIVIDEND_YIELD = _Definition(
    "dividend_yield_trailing",
    "Dividend yield (trailing twelve months)",
    MetricUnit.RATIO,
    "dividends per share with an ex-date in the last 12 months / price",
)
EV_EBITDA = _Definition(
    "ev_to_ebitda",
    "EV / EBITDA (last fiscal year)",
    MetricUnit.TIMES,
    "(price * share_capital / face value + net debt) / "
    "(profit_before_tax - finance_costs + depreciation + amortisation)",
)
DEFINITIONS = (PE_TRAILING, PE_ANNUAL, PB, MARKET_CAP, DIVIDEND_YIELD, EV_EBITDA)


def _blocked(
    definition: _Definition, code: str, reason: str, period: PeriodKey | None = None
) -> ValuationResult:
    return ValuationResult(
        definition.key,
        definition.name,
        definition.unit,
        definition.formula,
        MetricStatus.BLOCKED,
        period=period,
        reason_code=code,
        reason=reason,
    )


def _computed(
    definition: _Definition,
    value: Decimal,
    period: PeriodKey | None,
    inputs: tuple[InputUsed, ...] = (),
    dividends: tuple[DividendInput, ...] = (),
) -> ValuationResult:
    return ValuationResult(
        definition.key,
        definition.name,
        definition.unit,
        definition.formula,
        MetricStatus.COMPUTED,
        period=period,
        value=value if definition.unit is MetricUnit.MONETARY else _quantize(value),
        inputs=inputs,
        dividends=dividends,
    )


def _quantize(value: Decimal) -> Decimal:
    return value.quantize(RATIO_PLACES, rounding=ROUND_HALF_EVEN)


def _divide(numerator: Decimal, denominator: Decimal) -> Decimal:
    with localcontext() as context:
        context.prec = 34
        return numerator / denominator


def resolve_eps(facts: FactSet, period: PeriodKey) -> InputUsed:
    """EPS for the period: basic, else basic and diluted (reports print one or the other)."""
    problems: list[UnresolvedInput] = []
    for concept in EPS_CONCEPTS:
        try:
            return facts.resolve(concept, period)
        except UnresolvedInput as exc:
            problems.append(exc)
    conflict = next((p for p in problems if p.code == "conflicting_input"), None)
    raise conflict or problems[0]


def fiscal_year_start(end: date, year_end_month: int) -> date:
    """The first day of the fiscal year that contains ``end``."""
    year = end.year if end.month > year_end_month else end.year - 1
    last = calendar.monthrange(year, year_end_month)[1]
    return date(year, year_end_month, last) + timedelta(days=1)


def _year_earlier(day: date) -> date:
    year = day.year - 1
    return day.replace(year=year, day=min(day.day, calendar.monthrange(year, day.month)[1]))


def _eps_periods(facts: FactSet, on_or_before: date) -> list[PeriodKey]:
    """EPS periods ending by the price date, latest first."""
    return sorted(
        (p for p in facts.periods(EPS_CONCEPTS) if p[2] <= on_or_before),
        key=lambda p: p[2],
        reverse=True,
    )


def _pe(definition: _Definition, price: PriceInput, eps: InputUsed) -> ValuationResult:
    if eps.value <= 0:
        return _blocked(
            definition,
            "negative_denominator",
            f"EPS is {eps.value}; a P/E on zero or negative earnings is not meaningful",
            eps.period,
        )
    return _computed(definition, _divide(price.price, eps.value), eps.period, (eps,))


def _pe_annual(facts: FactSet, price: PriceInput) -> ValuationResult:
    annual = [p for p in _eps_periods(facts, price.trade_date) if p[0] is PeriodType.ANNUAL]
    if not annual:
        return _blocked(PE_ANNUAL, "missing_input", "no annual EPS before the price date")
    try:
        return _pe(PE_ANNUAL, price, resolve_eps(facts, annual[0]))
    except UnresolvedInput as exc:
        return _blocked(PE_ANNUAL, exc.code, exc.message, annual[0])


def _cumulative(period: PeriodKey, year_end_month: int) -> bool:
    """A period that runs from the start of its fiscal year (Q1, 6M, 9M or a full year)."""
    _, start, end = period
    return start == fiscal_year_start(end, year_end_month)


def trailing_parts(latest: PeriodKey) -> tuple[PeriodKey, PeriodKey, PeriodKey]:
    """(The year to date, the last fiscal year, the same months a year earlier): what the
    twelve months to ``latest``'s end add up from. ``latest`` runs from a fiscal year start."""
    period_type, start, end = latest
    if start is None:
        raise UnresolvedInput("missing_input", "the year-to-date period has no start date")
    prior_year = (PeriodType.ANNUAL, _year_earlier(start), start - timedelta(days=1))
    return latest, prior_year, (period_type, _year_earlier(start), _year_earlier(end))


def trailing_period(end: date) -> PeriodKey:
    """The twelve months to ``end``."""
    return (PeriodType.ANNUAL, _year_earlier(end) + timedelta(days=1), end)


def combine(
    concept: str, parts: tuple[InputUsed, ...], signs: tuple[int, ...], period: PeriodKey, how: str
) -> InputUsed:
    """One input worked out as the signed sum of ``parts``, keeping where each came from."""
    return InputUsed(
        concept=concept,
        value=sum((s * p.value for s, p in zip(signs, parts, strict=True)), Decimal(0)),
        period=period,
        fact_ids=tuple(sorted(i for p in parts for i in p.fact_ids)),
        document_ids=tuple(sorted({i for p in parts for i in p.document_ids})),
        pages=tuple(sorted({n for p in parts for n in p.pages})),
        derived_from=how,
        observation_ids=tuple(sorted(i for p in parts for i in p.observation_ids)),
        third_party_sources=tuple(sorted({s for p in parts for s in p.third_party_sources})),
    )


def _trailing_eps(facts: FactSet, latest: PeriodKey, year_end_month: int) -> InputUsed:
    """EPS for the twelve months to ``latest``'s end: the year to date, plus the last
    fiscal year, less the same months a year earlier."""
    if latest[0] is PeriodType.ANNUAL:
        return resolve_eps(facts, latest)
    try:
        periods = trailing_parts(latest)
    except UnresolvedInput as exc:
        raise UnresolvedInput(exc.code, "the year-to-date EPS has no start date") from exc
    return combine(
        "eps_trailing_twelve_months",
        tuple(resolve_eps(facts, p) for p in periods),
        (1, 1, -1),
        trailing_period(latest[2]),
        "year-to-date EPS + last fiscal year EPS - same months a year earlier",
    )


class TrailingEpsUnresolved(UnresolvedInput):
    """Trailing EPS cannot be worked out; ``period`` is the year to date it was tried for."""

    def __init__(self, code: str, message: str, period: PeriodKey | None = None) -> None:
        super().__init__(code, message)
        self.period = period


def latest_cumulative(
    facts: FactSet, concepts: tuple[str, ...], on_or_before: date, year_end_month: int
) -> PeriodKey | None:
    """The latest period ending by ``on_or_before`` that runs from a fiscal year start and
    has any of ``concepts``: the full year when one ends then, else the longest year to date."""
    cumulative = [
        p
        for p in facts.periods(concepts)
        if p[0] is not PeriodType.INSTANT
        and p[2] <= on_or_before
        and _cumulative(p, year_end_month)
    ]
    if not cumulative:
        return None
    latest_end = max(p[2] for p in cumulative)
    return max(
        (p for p in cumulative if p[2] == latest_end),
        key=lambda p: (p[0] is PeriodType.ANNUAL, -(p[1] or p[2]).toordinal()),
    )


def latest_trailing_eps(facts: FactSet, on_or_before: date, year_end_month: int) -> InputUsed:
    """EPS for the twelve months to the latest year-to-date period ending by ``on_or_before``.

    Raises ``TrailingEpsUnresolved`` when it cannot be worked out.
    """
    latest = latest_cumulative(facts, EPS_CONCEPTS, on_or_before, year_end_month)
    if latest is None:
        raise TrailingEpsUnresolved("missing_input", "no EPS before the price date")
    latest_end = latest[2]
    try:
        return _trailing_eps(facts, latest, year_end_month)
    except UnresolvedInput as exc:
        raise TrailingEpsUnresolved(
            exc.code,
            f"trailing EPS to {latest_end.isoformat()} needs the year to date, the last "
            f"fiscal year and the same months a year earlier: {exc.message}",
            latest,
        ) from exc


def _pe_trailing(facts: FactSet, price: PriceInput, year_end_month: int) -> ValuationResult:
    try:
        eps = latest_trailing_eps(facts, price.trade_date, year_end_month)
    except TrailingEpsUnresolved as exc:
        return _blocked(PE_TRAILING, exc.code, exc.message, exc.period)
    return _pe(PE_TRAILING, price, eps)


def latest_inputs(
    facts: FactSet, concepts: tuple[str, ...], on_or_before: date
) -> tuple[PeriodKey, list[InputUsed]]:
    """The latest balance-sheet date by ``on_or_before`` where every concept resolves.

    Raises the latest date's problem when no date has them all.
    """
    dates = sorted(
        (p for p in facts.periods(concepts) if p[0] is PeriodType.INSTANT and p[2] <= on_or_before),
        key=lambda p: p[2],
        reverse=True,
    )
    if not dates:
        raise UnresolvedInput(
            "missing_input", f"no balance sheet with {', '.join(concepts)} before the price date"
        )
    problems: list[UnresolvedInput] = []
    for period in dates:
        try:
            return period, [facts.resolve(concept, period) for concept in concepts]
        except UnresolvedInput as exc:
            problems.append(exc)
    raise problems[0]


def last_fiscal_year_inputs(
    facts: FactSet, concepts: tuple[str, ...], on_or_before: date
) -> tuple[PeriodKey, list[InputUsed]]:
    """Every concept for the last fiscal year ending by ``on_or_before``.

    Never an earlier year: a "last fiscal year" figure from an older year would
    mislead, so the problem with the last year is raised instead.
    """
    years = [
        p for p in facts.periods(concepts) if p[0] is PeriodType.ANNUAL and p[2] <= on_or_before
    ]
    if not years:
        raise UnresolvedInput(
            "missing_input", f"no fiscal year with {', '.join(concepts)} before the price date"
        )
    year = max(years, key=lambda p: p[2])
    try:
        return year, [facts.resolve(concept, year) for concept in concepts]
    except UnresolvedInput as exc:
        raise UnresolvedInput(
            exc.code, f"the last fiscal year, to {year[2].isoformat()}: {exc.message}"
        ) from exc


def _price_to_book(
    facts: FactSet, price: PriceInput, face_value: Decimal | None
) -> ValuationResult:
    if face_value is None:
        return _blocked(PB, "missing_input", "the company's face value is not recorded")
    try:
        period, (equity, capital) = latest_inputs(
            facts, ("total_equity", "share_capital"), price.trade_date
        )
    except UnresolvedInput as exc:
        return _blocked(PB, exc.code, exc.message)
    if equity.value <= 0:
        return _blocked(
            PB,
            "negative_denominator",
            f"total equity is {equity.value:,}; price to book is not meaningful",
            period,
        )
    book_per_share = _divide(equity.value * face_value, capital.value)
    return _computed(PB, _divide(price.price, book_per_share), period, (equity, capital))


def _market_cap(facts: FactSet, price: PriceInput, face_value: Decimal | None) -> ValuationResult:
    if face_value is None:
        return _blocked(MARKET_CAP, "missing_input", "the company's face value is not recorded")
    try:
        period, (capital,) = latest_inputs(facts, ("share_capital",), price.trade_date)
    except UnresolvedInput as exc:
        return _blocked(MARKET_CAP, exc.code, exc.message)
    return _computed(
        MARKET_CAP, _divide(price.price * capital.value, face_value), period, (capital,)
    )


def shares_in_issue(
    facts: FactSet, on_or_before: date, face_value: Decimal | None
) -> tuple[Decimal, InputUsed]:
    """Share capital / face value at the latest balance-sheet date by ``on_or_before``."""
    if face_value is None:
        raise UnresolvedInput("missing_input", "the company's face value is not recorded")
    _, (capital,) = latest_inputs(facts, ("share_capital",), on_or_before)
    return _divide(capital.value, face_value), capital


def _signed_sum(terms: tuple[tuple[int, str], ...], parts: list[InputUsed]) -> Decimal:
    return sum((sign * p.value for (sign, _), p in zip(terms, parts, strict=True)), Decimal(0))


def _ev_to_ebitda(facts: FactSet, price: PriceInput, face_value: Decimal | None) -> ValuationResult:
    concepts = tuple(c for _, c in NET_DEBT)
    try:
        shares, capital = shares_in_issue(facts, price.trade_date, face_value)
        _, debt_parts = latest_inputs(facts, concepts, price.trade_date)
        year, ebitda_parts = last_fiscal_year_inputs(
            facts, tuple(c for _, c in EBITDA), price.trade_date
        )
    except UnresolvedInput as exc:
        return _blocked(EV_EBITDA, exc.code, exc.message)
    ebitda = _signed_sum(EBITDA, ebitda_parts)
    if ebitda <= 0:
        return _blocked(
            EV_EBITDA,
            "negative_denominator",
            f"EBITDA is {ebitda:,}; EV / EBITDA is not meaningful",
            year,
        )
    enterprise_value = price.price * shares + _signed_sum(NET_DEBT, debt_parts)
    return _computed(
        EV_EBITDA,
        _divide(enterprise_value, ebitda),
        year,
        (capital, *debt_parts, *ebitda_parts),
    )


def _dividend_yield(price: PriceInput, dividends: tuple[DividendInput, ...]) -> ValuationResult:
    since = price.trade_date - timedelta(days=TRAILING_DIVIDEND_DAYS)
    paid = tuple(d for d in dividends if since < d.ex_date <= price.trade_date)
    if not paid:
        return _blocked(
            DIVIDEND_YIELD,
            "missing_input",
            f"no dividend with an ex-date from {since + timedelta(days=1)} to {price.trade_date}",
        )
    total = sum((d.dividend_per_share for d in paid), Decimal(0))
    return _computed(DIVIDEND_YIELD, _divide(total, price.price), None, dividends=paid)


def value(
    facts: FactSet,
    *,
    price: PriceInput,
    dividends: tuple[DividendInput, ...],
    face_value: Decimal | None,
    fiscal_year_end_month: int,
) -> list[ValuationResult]:
    """Every multiple at ``price``, from inputs dated on or before its trading day."""
    return [
        _pe_trailing(facts, price, fiscal_year_end_month),
        _pe_annual(facts, price),
        _price_to_book(facts, price, face_value),
        _market_cap(facts, price, face_value),
        _dividend_yield(price, dividends),
        _ev_to_ebitda(facts, price, face_value),
    ]


def valuation_fingerprint(
    facts: FactSet,
    *,
    price: PriceInput,
    dividends: tuple[DividendInput, ...],
    face_value: Decimal | None,
) -> str:
    """Identifies the exact inputs of a valuation (with both engine versions)."""
    rows = [
        VALUATION_VERSION,
        input_fingerprint(facts),
        f"price|{price.price_id}|{price.trade_date}|{price.price}|{price.currency}",
        f"face_value|{face_value}",
        *sorted(f"dividend|{d.event_id}|{d.ex_date}|{d.dividend_per_share}" for d in dividends),
    ]
    return hashlib.sha256("\n".join(rows).encode()).hexdigest()
