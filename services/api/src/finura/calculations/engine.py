"""Deterministic metric calculation over verified financial facts.

Pure functions: the same facts and ``CALCULATION_VERSION`` always produce the
same results. Nothing is estimated or filled in: a metric whose inputs are
missing, conflicting or not meaningful is reported as blocked with the reason.

Where no verified fact (or derivation from verified facts) exists, a
third-party figure may stand in. The result is then provisional, and every
input says where it came from; verified and third-party values are never
mixed silently.
"""

import calendar
import hashlib
import uuid
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_EVEN, Decimal, localcontext
from enum import StrEnum

from finura.calculations.definitions import (
    CALCULATION_VERSION,
    DERIVED_CONCEPTS,
    GROWTH,
    METRICS,
    Basis,
    GrowthDefinition,
    MetricDefinition,
    MetricUnit,
    Term,
)
from finura.financials.enums import PeriodType
from finura.normalization.periods import months_before

RATIO_PLACES = Decimal("1e-10")
"""Ratios and multiples are rounded half-even to 10 decimal places; amounts are exact."""

PeriodKey = tuple[PeriodType, date | None, date]


class MetricStatus(StrEnum):
    COMPUTED = "computed"
    BLOCKED = "blocked"
    NOT_APPLICABLE = "not_applicable"


@dataclass(frozen=True)
class FactInput:
    """The parts of a verified financial fact a calculation uses."""

    fact_id: uuid.UUID
    concept: str
    value: Decimal
    currency: str | None
    period_type: PeriodType
    period_start: date | None
    period_end: date
    document_id: uuid.UUID
    page_number: int | None

    @property
    def period(self) -> PeriodKey:
        return (self.period_type, self.period_start, self.period_end)


@dataclass(frozen=True)
class ThirdPartyInput:
    """A third-party figure that may stand in for a missing verified fact."""

    observation_id: uuid.UUID
    source: str
    concept: str
    value: Decimal
    precision: Decimal
    """The rounding unit of the source's figure."""
    currency: str | None
    period_type: PeriodType
    period_start: date | None
    period_end: date

    @property
    def period(self) -> PeriodKey:
        return (self.period_type, self.period_start, self.period_end)


@dataclass(frozen=True)
class InputUsed:
    concept: str
    value: Decimal
    period: PeriodKey
    fact_ids: tuple[uuid.UUID, ...]
    document_ids: tuple[uuid.UUID, ...]
    pages: tuple[int, ...]
    derived_from: str | None = None
    """Formula when the input itself was derived from other facts."""
    observation_ids: tuple[uuid.UUID, ...] = ()
    """Third-party figures used in place of verified facts."""
    third_party_sources: tuple[str, ...] = ()

    @property
    def third_party(self) -> bool:
        return bool(self.observation_ids)


@dataclass(frozen=True)
class MetricResult:
    key: str
    name: str
    category: str
    unit: MetricUnit
    formula: str
    status: MetricStatus
    period: PeriodKey | None
    value: Decimal | None = None
    currency: str | None = None
    reason_code: str | None = None
    reason: str | None = None
    inputs: tuple[InputUsed, ...] = ()

    @property
    def provisional(self) -> bool:
        """Computed with at least one third-party figure in place of a verified fact."""
        return self.status is MetricStatus.COMPUTED and any(i.third_party for i in self.inputs)


class UnresolvedInput(Exception):  # noqa: N818 - an outcome, not a fault
    """An input that cannot be resolved; ``code`` is the reason code a result reports."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _describe(period: PeriodKey) -> str:
    period_type, start, end = period
    if period_type is PeriodType.INSTANT:
        return f"at {end.isoformat()}"
    return f"{period_type.value} {start.isoformat() if start else '?'}..{end.isoformat()}"


class FactSet:
    """Verified facts of one company and one statement scope, indexed for lookup,
    with any third-party figures that may stand in for missing ones."""

    def __init__(
        self, facts: Iterable[FactInput], third_party: Iterable[ThirdPartyInput] = ()
    ) -> None:
        self._index: dict[tuple[str, PeriodKey], list[FactInput]] = defaultdict(list)
        for fact in facts:
            self._index[(fact.concept, fact.period)].append(fact)
        self._fallback: dict[tuple[str, PeriodKey], list[ThirdPartyInput]] = defaultdict(list)
        for figure in third_party:
            self._fallback[(figure.concept, figure.period)].append(figure)
        for figures in self._fallback.values():
            figures.sort(key=lambda f: (f.precision, f.source, f.observation_id))

    @property
    def facts(self) -> list[FactInput]:
        return [f for group in self._index.values() for f in group]

    @property
    def third_party(self) -> list[ThirdPartyInput]:
        return [f for group in self._fallback.values() for f in group]

    def periods(self, concepts: Iterable[str]) -> set[PeriodKey]:
        wanted = set(concepts)
        for concept in list(wanted):
            wanted.update(c for _, c in DERIVED_CONCEPTS.get(concept, ()))
        return {period for concept, period in (*self._index, *self._fallback) if concept in wanted}

    def resolve(self, concept: str, period: PeriodKey) -> InputUsed:
        """A verified value (read or derived), else one that uses third-party figures."""
        try:
            return self._resolve(concept, period, fallback=False)
        except UnresolvedInput as verified_only:
            if not self._fallback:
                raise
            try:
                return self._resolve(concept, period, fallback=True)
            except UnresolvedInput as exc:
                raise exc if exc.code == "conflicting_input" else verified_only from None

    def _resolve(self, concept: str, period: PeriodKey, *, fallback: bool) -> InputUsed:
        found = self._index.get((concept, period), [])
        if found:
            values = {f.value for f in found}
            if len(values) > 1:
                raise UnresolvedInput(
                    "conflicting_input",
                    f"verified facts disagree on {concept} {_describe(period)}: "
                    + ", ".join(sorted(str(v) for v in values)),
                )
            return InputUsed(
                concept=concept,
                value=found[0].value,
                period=period,
                fact_ids=tuple(sorted(f.fact_id for f in found)),
                document_ids=tuple(sorted({f.document_id for f in found})),
                pages=tuple(sorted({f.page_number for f in found if f.page_number is not None})),
            )
        figures = self._fallback.get((concept, period), []) if fallback else []
        if figures:
            return self._third_party(concept, period, figures)
        if concept in DERIVED_CONCEPTS:
            terms = DERIVED_CONCEPTS[concept]
            try:
                parts = [self._resolve(c, period, fallback=fallback) for _, c in terms]
            except UnresolvedInput as exc:
                raise UnresolvedInput(
                    exc.code,
                    f"no verified {concept} {_describe(period)}, and it cannot be derived as "
                    f"{_formula(terms)}: {exc.message}",
                ) from exc
            value = sum(
                (sign * p.value for (sign, _), p in zip(terms, parts, strict=True)), Decimal(0)
            )
            return InputUsed(
                concept=concept,
                value=value,
                period=period,
                fact_ids=tuple(sorted(i for p in parts for i in p.fact_ids)),
                document_ids=tuple(sorted({i for p in parts for i in p.document_ids})),
                pages=tuple(sorted({n for p in parts for n in p.pages})),
                derived_from=_formula(terms),
                observation_ids=tuple(sorted(i for p in parts for i in p.observation_ids)),
                third_party_sources=tuple(
                    sorted({s for p in parts for s in p.third_party_sources})
                ),
            )
        raise UnresolvedInput("missing_input", f"no verified {concept} {_describe(period)}")

    @staticmethod
    def _third_party(concept: str, period: PeriodKey, figures: list[ThirdPartyInput]) -> InputUsed:
        """The most precise figure, when every source agrees within its rounding."""
        best = figures[0]
        disagree = [
            f for f in figures if abs(f.value - best.value) > (f.precision + best.precision) / 2
        ]
        if disagree:
            raise UnresolvedInput(
                "conflicting_input",
                f"no verified {concept} {_describe(period)}, and third-party sources disagree: "
                + ", ".join(f"{f.source} {f.value}" for f in (best, *disagree)),
            )
        return InputUsed(
            concept=concept,
            value=best.value,
            period=period,
            fact_ids=(),
            document_ids=(),
            pages=(),
            observation_ids=(best.observation_id,),
            third_party_sources=(best.source,),
        )

    def currencies(self, inputs: Iterable[InputUsed]) -> set[str]:
        ids = {i for used in inputs for i in (*used.fact_ids, *used.observation_ids)}
        return {f.currency for f in self.facts if f.fact_id in ids and f.currency} | {
            f.currency for f in self.third_party if f.observation_id in ids and f.currency
        }


def _formula(terms: tuple[Term, ...]) -> str:
    text = " ".join(f"{'+' if sign > 0 else '-'} {concept}" for sign, concept in terms)
    return text.removeprefix("+ ")


def _sum(terms: tuple[Term, ...], inputs: dict[str, InputUsed]) -> Decimal:
    return sum((sign * inputs[concept].value for sign, concept in terms), Decimal(0))


def _quantize(value: Decimal) -> Decimal:
    return value.quantize(RATIO_PLACES, rounding=ROUND_HALF_EVEN)


def _blocked(
    definition: MetricDefinition | GrowthDefinition,
    period: PeriodKey | None,
    code: str,
    reason: str,
) -> MetricResult:
    return MetricResult(
        key=definition.key,
        name=definition.name,
        category=definition.category.value,
        unit=definition.unit,
        formula=definition.formula,
        status=MetricStatus.BLOCKED,
        period=period,
        reason_code=code,
        reason=reason,
    )


def _not_applicable(definition: MetricDefinition | GrowthDefinition, sector: str) -> MetricResult:
    return MetricResult(
        key=definition.key,
        name=definition.name,
        category=definition.category.value,
        unit=definition.unit,
        formula=definition.formula,
        status=MetricStatus.NOT_APPLICABLE,
        period=None,
        reason_code="not_applicable_to_sector",
        reason=f"not meaningful for the {sector} sector",
    )


def _metric_periods(definition: MetricDefinition, facts: FactSet) -> list[PeriodKey]:
    if definition.basis is Basis.INSTANT:
        candidates = facts.periods(definition.concepts)
        return sorted((p for p in candidates if p[0] is PeriodType.INSTANT), key=_order)
    concepts = (
        [c for _, c in definition.numerator]
        if definition.basis is Basis.AVERAGE_BALANCE
        else definition.concepts
    )
    candidates = facts.periods(concepts)
    return sorted((p for p in candidates if p[0] is not PeriodType.INSTANT), key=_order)


def _order(period: PeriodKey) -> tuple[date, str, date]:
    period_type, start, end = period
    return (end, period_type.value, start or date.min)


def _requests(definition: MetricDefinition, period: PeriodKey) -> list[tuple[str, str, PeriodKey]]:
    """(slot, concept, period) for every input the metric needs in this period."""
    requests = [(concept, concept, period) for _, concept in definition.numerator]
    if definition.basis is not Basis.AVERAGE_BALANCE:
        return requests + [(concept, concept, period) for _, concept in definition.denominator]
    _, start, end = period
    opening = (start or end) - timedelta(days=1)
    for _, concept in definition.denominator:
        requests.append((f"{concept}@opening", concept, (PeriodType.INSTANT, None, opening)))
        requests.append((f"{concept}@closing", concept, (PeriodType.INSTANT, None, end)))
    return requests


def _compute_metric(
    definition: MetricDefinition, period: PeriodKey, facts: FactSet
) -> MetricResult:
    inputs: dict[str, InputUsed] = {}
    problems: list[UnresolvedInput] = []
    for slot, concept, when in _requests(definition, period):
        try:
            inputs[slot] = facts.resolve(concept, when)
        except UnresolvedInput as exc:
            problems.append(exc)
    if problems:
        code = (
            "conflicting_input"
            if any(p.code == "conflicting_input" for p in problems)
            else "missing_input"
        )
        return _blocked(definition, period, code, "; ".join(p.message for p in problems))
    average_of = [used for slot, used in inputs.items() if "@" in slot]

    used = tuple(inputs.values())
    currencies = facts.currencies(used)
    if len(currencies) > 1:
        return _blocked(
            definition,
            period,
            "currency_mismatch",
            f"inputs are in different currencies: {', '.join(sorted(currencies))}",
        )

    with localcontext() as context:
        context.prec = 34
        numerator = _sum(definition.numerator, inputs)
        if not definition.denominator:
            value = numerator
        else:
            if definition.basis is Basis.AVERAGE_BALANCE:
                denominator = sum((i.value for i in average_of), Decimal(0)) / len(average_of)
            else:
                denominator = _sum(definition.denominator, inputs)
            if denominator == 0:
                return _blocked(
                    definition,
                    period,
                    "zero_denominator",
                    f"denominator ({_formula(definition.denominator)}) is zero",
                )
            if definition.positive_denominator and denominator < 0:
                return _blocked(
                    definition,
                    period,
                    "negative_denominator",
                    f"denominator ({_formula(definition.denominator)}) is {denominator:,}; "
                    "the ratio is not meaningful",
                )
            value = _quantize(numerator / denominator)

    return MetricResult(
        key=definition.key,
        name=definition.name,
        category=definition.category.value,
        unit=definition.unit,
        formula=definition.formula,
        status=MetricStatus.COMPUTED,
        period=period,
        value=value,
        currency=next(iter(currencies)) if definition.unit is MetricUnit.MONETARY else None,
        inputs=tuple(used),
    )


def _shift_year(day: date, years: int) -> date:
    year = day.year + years
    return day.replace(year=year, day=min(day.day, calendar.monthrange(year, day.month)[1]))


def _fiscal_year_end_before(day: date, fiscal_year_end_month: int) -> date:
    """The last fiscal year-end strictly before ``day``."""
    for year in (day.year, day.year - 1):
        last = calendar.monthrange(year, fiscal_year_end_month)[1]
        candidate = date(year, fiscal_year_end_month, last)
        if candidate < day:
            return candidate
    raise AssertionError("unreachable")  # pragma: no cover


def _comparison(
    definition: GrowthDefinition, period: PeriodKey, fiscal_year_end_month: int
) -> PeriodKey | None:
    period_type, start, end = period
    if definition.comparison == "prior_year" and period_type is not PeriodType.INSTANT:
        return (period_type, _shift_year(start, -1) if start else None, _shift_year(end, -1))
    if definition.comparison == "prior_quarter" and period_type is PeriodType.QUARTER and start:
        previous_end = start - timedelta(days=1)
        return (PeriodType.QUARTER, months_before(previous_end, 3), previous_end)
    if definition.comparison == "fiscal_year_end" and period_type is PeriodType.INSTANT:
        return (PeriodType.INSTANT, None, _fiscal_year_end_before(end, fiscal_year_end_month))
    return None


def _compute_growth(
    definition: GrowthDefinition, period: PeriodKey, base_period: PeriodKey, facts: FactSet
) -> MetricResult:
    try:
        current = facts.resolve(definition.concept, period)
        base = facts.resolve(definition.concept, base_period)
    except UnresolvedInput as exc:
        return _blocked(definition, period, exc.code, exc.message)
    if base.value <= 0:
        return _blocked(
            definition,
            period,
            "non_positive_base",
            f"growth from a base of {base.value:,} ({_describe(base_period)}) is not meaningful",
        )
    with localcontext() as context:
        context.prec = 34
        value = _quantize(current.value / base.value - 1)
    return MetricResult(
        key=definition.key,
        name=definition.name,
        category=definition.category.value,
        unit=definition.unit,
        formula=definition.formula,
        status=MetricStatus.COMPUTED,
        period=period,
        value=value,
        inputs=(current, base),
    )


def calculate(
    facts: FactSet, *, sector_code: str, fiscal_year_end_month: int
) -> list[MetricResult]:
    """Every defined metric for every period its inputs allow."""
    results: list[MetricResult] = []
    for definition in METRICS:
        if sector_code in definition.excluded_sectors:
            results.append(_not_applicable(definition, sector_code))
            continue
        periods = _metric_periods(definition, facts)
        if not periods:
            results.append(
                _blocked(
                    definition,
                    None,
                    "missing_input",
                    f"no verified facts for {', '.join(definition.concepts)}",
                )
            )
        results.extend(_compute_metric(definition, p, facts) for p in periods)

    for growth in GROWTH:
        if sector_code in growth.excluded_sectors:
            results.append(_not_applicable(growth, sector_code))
            continue
        evaluated = 0
        for period in sorted(facts.periods([growth.concept]), key=_order):
            base = _comparison(growth, period, fiscal_year_end_month)
            if base is not None:
                results.append(_compute_growth(growth, period, base, facts))
                evaluated += 1
        if not evaluated:
            results.append(
                _blocked(
                    growth,
                    None,
                    "missing_input",
                    f"no verified {growth.concept} for a period with a "
                    f"{growth.comparison.replace('_', ' ')} comparison",
                )
            )
    return results


def input_fingerprint(facts: FactSet) -> str:
    """Identifies the exact inputs of a calculation (with the calculation version)."""
    rows = sorted(
        f"{f.fact_id}|{f.concept}|{f.value}|{f.period_type.value}|{f.period_start}|{f.period_end}"
        for f in facts.facts
    ) + sorted(
        f"third_party|{f.observation_id}|{f.source}|{f.concept}|{f.value}|{f.precision}|"
        f"{f.period_type.value}|{f.period_start}|{f.period_end}"
        for f in facts.third_party
    )
    payload = "\n".join([CALCULATION_VERSION, *rows]).encode()
    return hashlib.sha256(payload).hexdigest()
