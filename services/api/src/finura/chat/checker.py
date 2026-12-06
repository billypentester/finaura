"""Checks every figure in an answer against the fact sheet's figure index.

A figure in the answer is a claim. It is found in the facts when an indexed
figure rounds to it at the precision the answer wrote it with ("19.98%" and
"20%" are both found from 19.98) and its unit fits: a percentage only matches
a percentage, a multiple a multiple, a rupee amount a rupee amount. Amounts in
billions are compared in millions, as the sheet writes them. Percentages,
multiples and rupee figures are checked whatever their size; only bare small
whole numbers (counts such as "5 years") and labels and dates are left alone.

The words around a found figure are then compared with what the index says it
measures, and a mismatch is reported: another metric ("price to book 9.69x"
when 9.69x is the P/E), another company, another model or case, another period,
or the wrong side of the price. Wording the checker does not recognise is never
reported, so a report is a lead to check, not proof of an error.

A figure not in the facts is reported as unsupported (the model worked it out
or made it up), unless it was copied from the question, which is reported on
its own: the user wrote it, and Finura did not check it.
"""

import itertools
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from finura.chat.figures import (
    CLOSED_SUBJECTS,
    SUBJECTS,
    Direction,
    FactSheet,
    PeriodToken,
    SheetFigure,
    SheetUnit,
    period_tokens,
)
from finura.valuation.fcf import BASE_NAMES, BaseMethod

SMALL_COUNT = 12
"""Bare whole numbers up to this are taken as counts ("5 years") and not checked."""
EXPECTED_SHOWN = 3


class FigureIssue(StrEnum):
    UNSUPPORTED = "unsupported"
    """No figure in the facts: worked out or made up by the model."""
    FROM_QUESTION = "from_question"
    """Copied from the question; not Finura's data."""
    WRONG_METRIC = "wrong_metric"
    WRONG_COMPANY = "wrong_company"
    WRONG_MODEL = "wrong_model"
    WRONG_SCENARIO = "wrong_scenario"
    WRONG_PERIOD = "wrong_period"
    REVERSED_DIRECTION = "reversed_direction"


MISATTRIBUTED = frozenset(
    {
        FigureIssue.WRONG_METRIC,
        FigureIssue.WRONG_COMPANY,
        FigureIssue.WRONG_MODEL,
        FigureIssue.WRONG_SCENARIO,
        FigureIssue.WRONG_PERIOD,
        FigureIssue.REVERSED_DIRECTION,
    }
)


@dataclass(frozen=True)
class FigureCheck:
    figure: str
    """As the answer wrote it."""
    issue: FigureIssue
    message: str
    expected: tuple[str, ...] = ()
    """What the facts attach to that number, when they have it."""
    number: str = ""
    """The number alone, as ``unsupported_figures`` has always listed it: "17.64" for
    "17.64%", "72,553.2" for "72,553.2m", "483.9bn" for itself."""


class _Kind(StrEnum):
    PERCENT = "percent"
    TIMES = "times"
    AMOUNT = "amount"
    """Scaled: "27.5bn", "1,439m"."""
    MONEY = "money"
    """In rupees, a price, per-share figure or amount: "PKR 579.46"."""
    PLAIN = "plain"


_FITS = {
    _Kind.PERCENT: frozenset({SheetUnit.PERCENT}),
    _Kind.TIMES: frozenset({SheetUnit.TIMES}),
    _Kind.AMOUNT: frozenset({SheetUnit.PKR_MILLIONS, SheetUnit.SHARES_MILLIONS}),
    _Kind.MONEY: frozenset({SheetUnit.PKR, SheetUnit.PKR_MILLIONS}),
    _Kind.PLAIN: frozenset(SheetUnit),
}
_KIND_NAMES = {
    _Kind.PERCENT: "a percentage",
    _Kind.TIMES: "a multiple",
    _Kind.AMOUNT: "an amount",
    _Kind.MONEY: "a rupee figure",
}
_LISTED_SCALES = frozenset({"bn", "billion", "trillion", "tn"})
"""Scales the bare number keeps, as the first checker read them."""
_SCALE = {
    "m": 1,
    "mn": 1,
    "million": 1,
    "bn": 1_000,
    "billion": 1_000,
    "trillion": 1_000_000,
    "tn": 1_000_000,
}
# Labels and dates are not figures: FY2025, FY2026 9M, Q3 FY2026, 2026-03-31, 9M.
_LABEL = re.compile(
    r"\bFY\s?\d{4}(?:\s+(?:Q[1-4]|\d{1,2}M))?\b|\b(?:Q[1-4]|\d{1,2}M)\s+FY\s?\d{4}\b"
    r"|\b\d{4}-\d{2}-\d{2}\b|\b(?:3|6|9|12)M\b"
)
# Not part of a word (Q3, H1) or of a longer number.
_NUMBER = re.compile(
    r"(?<![\w.,])(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?(?![\w,]*\d)"
    r"(?:\s*(bn|billion|trillion|tn|mn|million|m)\b)?"
    r"(?:\s*(%|percent\b|per cent\b|x\b|times\b))?",
    re.IGNORECASE,
)
_CURRENCY_BEFORE = re.compile(r"(?:PKR|Rs\.?|rupees?)\s*$", re.IGNORECASE)
_PER_SHARE_AFTER = re.compile(r"^\s*(?:per share|a share|/share)", re.IGNORECASE)
_SENTENCE = re.compile(r"(?<=[.!?;])\s+|\n+")
_CLAUSE_END = re.compile(
    r"[,;()]|\b(?:and|while|but|whereas|against|versus|vs)\b|\.(?:\s|$)", re.IGNORECASE
)
_SCENARIO = re.compile(r"\b(bear|base|bull)(?:[- ]case|\s+scenario)\b|\b(bear|bull)\b", re.I)
_ABOVE = re.compile(r"\babove\b|\bupside\b|\bpremium to\b|\bhigher than\b|\bexceeds?\b", re.I)
_BELOW = re.compile(
    r"\bbelow\b|\bdownside\b|(?<!dividend )\bdiscount to\b|\blower than\b|\bunder\b|\bshort of\b",
    re.I,
)
# A subject named as what something is set against ("below the share price"), not as the
# figure's own subject.
_COMPARED_TO = re.compile(
    r"(?:above|below|than|versus|vs\.?|against|under|over|to)\s+(?:the|its|a|an)?\s*$", re.I
)
_SENSITIVITY_CUE = re.compile(
    r"sensitiv|\bif\b|\bwould\b|\branges?\b|\bbetween\b|\bcell|\btable\b|\bvar(?:y|ies)\b"
    r"|\bmoves?\b|\bat a (?:cost|terminal|discount)",
    re.I,
)
# How an answer names a discounted cash flow's free cash flow base (group names are methods).
_DCF_BASE = re.compile(
    r"(?P<trailing_twelve_months>trailing[- ]twelve[- ]months?|\bttm\b)"
    r"|(?P<three_year_average>\b(?:three|3)[- ]year(?:s'?)?\s+average|average of (?:the )?"
    r"(?:last |latest )?(?:three|3)\b)"
    r"|(?P<five_year_average>\b(?:five|5)[- ]year(?:s'?)?\s+average|average of (?:the )?"
    r"(?:last |latest )?(?:five|5)\b)"
    r"|(?P<normalized_fcf>\bnormali[sz]ed\b)"
    r"|(?P<last_fiscal_year>\b(?:last|latest) fiscal year)",
    re.I,
)
_ALTERNATIVE_CUE = re.compile(
    r"\balternative|\bother (?:free cash flow )?bases?\b|\bfor comparison\b", re.I
)
_CALCULATION_CUE = re.compile(
    r"\baverag|\bimpl(?:y|ies|ied)\b|\bdifference\b|\bcombined\b|\bgap\b|\bblended\b"
    r"|\bmidpoint\b|\bsum\b|\btotal of\b|\bwould be\b",
    re.I,
)


@dataclass(frozen=True)
class _Claim:
    written: str
    number: str
    """Without its unit (see ``FigureCheck.number``)."""
    value: Decimal
    """In the sheet's units (millions for scaled amounts)."""
    step: Decimal
    """The precision it was written to, in the same units."""
    kind: _Kind
    start: int
    end: int

    @property
    def is_count(self) -> bool:
        return (
            self.kind is _Kind.PLAIN
            and self.step == 1
            and self.value <= SMALL_COUNT
            and "," not in self.written
        )

    def rounds_from(self, value: Decimal) -> bool:
        """Whether ``value``, rounded to the precision written, is this figure."""
        return (abs(value) / self.step).quantize(Decimal(1)) * self.step == abs(self.value)


def _claims(text: str) -> list[_Claim]:
    """Every figure written in ``text``, with its position; labels and dates left out."""
    masked = _LABEL.sub(lambda m: " " * len(m[0]), text)
    found: list[_Claim] = []
    for match in _NUMBER.finditer(masked):
        whole, fraction, scale, unit = match.groups()
        written = Decimal((whole + (fraction or "")).replace(",", ""))
        exponent = written.as_tuple().exponent
        step = Decimal(1).scaleb(exponent if isinstance(exponent, int) else 0)
        factor = _SCALE[scale.lower()] if scale else 1
        marker = (unit or "").lower()
        if marker in ("%", "percent", "per cent"):
            kind = _Kind.PERCENT
        elif marker in ("x", "times"):
            kind = _Kind.TIMES
        elif scale:
            kind = _Kind.AMOUNT
        elif _CURRENCY_BEFORE.search(text[max(0, match.start() - 8) : match.start()]) or (
            _PER_SHARE_AFTER.match(text[match.end() :])
        ):
            kind = _Kind.MONEY
        else:
            kind = _Kind.PLAIN
        listed_end = (
            match.end(3)
            if scale and scale.lower() in _LISTED_SCALES
            else match.end(2)
            if fraction
            else match.end(1)
        )
        found.append(
            _Claim(
                match.group(0).strip(),
                text[match.start() : listed_end].strip(),
                written * factor,
                step * factor,
                kind,
                match.start(),
                match.end(),
            )
        )
    return found


def _kinds_fit(claim: _Kind, other: _Kind) -> bool:
    """Whether two written figures can be the same number, by how they were written."""
    exact = {_Kind.PERCENT, _Kind.TIMES}
    if claim in exact or other in exact:
        return claim == other or _Kind.PLAIN in (claim, other)
    return True


@dataclass(frozen=True)
class _Context:
    """What the words around a claim say it is. A subject, company or case not named beside
    the claim is the last one named in its sentence: it narrows what the claim can mean,
    but a mismatch with it is not reported (the sentence may have moved on)."""

    subject: str | None
    subject_named: bool
    entity: str | None
    entity_named: bool
    scenario: str | None
    scenario_named: bool
    periods: frozenset[PeriodToken]
    direction: Direction | None
    sensitivity: bool
    """The sentence speaks of a sensitivity ("if", "would", "range")."""
    dcf_base: BaseMethod | None
    dcf_base_named: bool
    alternative: bool
    """The sentence speaks of an alternative free cash flow base ("alternative", or one named)."""
    worked_out: bool
    """The sentence speaks of a calculation ("average", "implies", "difference")."""


def _subject_matches(text: str) -> list[tuple[int, int, str]]:
    return [
        (match.start(), match.end(), key)
        for key, subject in SUBJECTS.items()
        for match in subject.pattern.finditer(text)
        if not _COMPARED_TO.search(text[: match.start()])
    ]


def _pick(matches: list[tuple[int, int, str]], *, nearest_end: bool) -> str | None:
    """The match nearest the claim (the last one before it, or the first after it), and of
    the matches overlapping it the longest: "trailing P/E" over "P/E"."""
    if not matches:
        return None
    anchor = max(matches, key=lambda m: m[1]) if nearest_end else min(matches, key=lambda m: m[0])
    overlapping = [m for m in matches if m[0] < anchor[1] and m[1] > anchor[0]]
    return max(overlapping, key=lambda m: m[1] - m[0])[2]


def _fits_subject(claim: _Claim, key: str) -> bool:
    return claim.kind is _Kind.PLAIN or bool(SUBJECTS[key].units & _FITS[claim.kind])


def _subject(claim: _Claim, before: str, after: str) -> tuple[str | None, bool]:
    """The subject named nearest the claim that a figure in its unit can have, and whether
    another subject was named instead."""
    named = False
    for text, nearest_end in ((before, True), (after, False)):
        key = _pick(_subject_matches(text), nearest_end=nearest_end)
        if key is None:
            continue
        if _fits_subject(claim, key):
            return key, False
        named = True
    return None, named


def _nearest(pattern: re.Pattern[str], before: str, after: str) -> str | None:
    """The last match of ``pattern`` before the claim, else the first after it."""
    found = list(pattern.finditer(before))
    match = found[-1] if found else pattern.search(after)
    if match is None:
        return None
    return next((g for g in match.groups() if g), match[0])


def _nearest_base(before: str, after: str) -> BaseMethod | None:
    """The free cash flow base named last before the claim, else first after it."""
    found = list(_DCF_BASE.finditer(before))
    match = found[-1] if found else _DCF_BASE.search(after)
    return BaseMethod(match.lastgroup) if match is not None and match.lastgroup else None


def _direction(span: str) -> Direction | None:
    above, below = bool(_ABOVE.search(span)), bool(_BELOW.search(span))
    if above == below:
        return None
    return Direction.ABOVE if above else Direction.BELOW


def _contexts(text: str, claims: list[_Claim], entities: Sequence[str]) -> dict[int, _Context]:
    """Each claim's context, from the words between it and its neighbours in the sentence.
    A claim whose words name no subject, company or case takes the last one named in the
    sentence ("EFERT's P/E is 12.41x and its yield 6.00%")."""
    entity_pattern = (
        re.compile(rf"\b({'|'.join(re.escape(e) for e in entities)})\b") if entities else None
    )
    contexts: dict[int, _Context] = {}
    bounds = [0, *(m.end() for m in _SENTENCE.finditer(text)), len(text)]
    for sentence_start, sentence_end in itertools.pairwise(bounds):
        inside = [c for c in claims if sentence_start <= c.start < sentence_end and not c.is_count]
        sentence = text[sentence_start:sentence_end]
        last_subject: str | None = None
        last_entity: str | None = None
        last_scenario: str | None = None
        last_base: BaseMethod | None = None
        bases_named = {BaseMethod(m.lastgroup) for m in _DCF_BASE.finditer(sentence) if m.lastgroup}
        alternative = _ALTERNATIVE_CUE.search(sentence) is not None or bool(
            bases_named - {BaseMethod.LAST_FISCAL_YEAR}
        )
        for position, claim in enumerate(inside):
            start = inside[position - 1].end if position else sentence_start
            end = inside[position + 1].start if position + 1 < len(inside) else sentence_end
            before = text[start : claim.start]
            # Words after a figure describe it only up to the clause's end ("9.69x P/E,
            # and its price to book ..."): what follows belongs to the next figure.
            after = _CLAUSE_END.split(text[claim.end : end], maxsplit=1)[0]
            subject, named_other = _subject(claim, before, after)
            if subject is None and not named_other and last_subject is not None:
                inherited = last_subject if _fits_subject(claim, last_subject) else None
            else:
                inherited = None
            last_subject = subject or (None if named_other else last_subject)
            entity = _nearest(entity_pattern, before, after) if entity_pattern is not None else None
            found_scenario = _nearest(_SCENARIO, before, after)
            scenario = found_scenario.lower() if found_scenario else None
            base = _nearest_base(before, after)
            contexts[claim.start] = _Context(
                subject=subject or inherited,
                subject_named=subject is not None,
                entity=entity or last_entity,
                entity_named=entity is not None,
                scenario=scenario or last_scenario,
                scenario_named=scenario is not None,
                periods=period_tokens(before + " " + after),
                direction=_direction(before + " " + after),
                sensitivity=_SENSITIVITY_CUE.search(sentence) is not None,
                dcf_base=base or last_base,
                dcf_base_named=base is not None,
                alternative=alternative,
                worked_out=_CALCULATION_CUE.search(sentence) is not None,
            )
            last_entity = entity or last_entity
            last_scenario = scenario or last_scenario
            last_base = base or last_base
    return contexts


def _periods_fit(said: frozenset[PeriodToken], figure: SheetFigure) -> bool:
    comparable = [
        verdict
        for token in said
        for own in figure.periods
        if (verdict := token.compatible(own)) is not None
    ]
    return not comparable or any(comparable)


def _expected(figures: Sequence[SheetFigure]) -> tuple[str, ...]:
    return tuple(f.description for f in figures[:EXPECTED_SHOWN])


def _misattributed(
    claim: _Claim, issue: FigureIssue, why: str, figures: Sequence[SheetFigure]
) -> FigureCheck:
    where = "; ".join(f.description for f in figures[:EXPECTED_SHOWN])
    return FigureCheck(
        claim.written,
        issue,
        f"{claim.written} {why}. In the facts it is {where}.",
        _expected(figures),
        claim.number,
    )


def _attribution(claim: _Claim, context: _Context, found: list[SheetFigure]) -> FigureCheck | None:
    """Whether the words around a claim fit what the facts say the figure is."""
    candidates = found
    if context.subject is not None:
        subject = SUBJECTS[context.subject]
        matching = [f for f in candidates if context.subject in f.subjects]
        judged = context.subject in CLOSED_SUBJECTS or all(f.subjects for f in candidates)
        if not matching and context.subject_named and judged:
            models = {"dcf", "ddm"}
            issue = (
                FigureIssue.WRONG_MODEL
                if context.subject in models and any(f.subjects & models for f in candidates)
                else FigureIssue.WRONG_METRIC
            )
            return _misattributed(claim, issue, f"is not the {subject.name}", candidates)
        candidates = matching or candidates
    # Each test narrows the figures the words can mean; none left is a mismatch, reported
    # when the words beside the claim said it (not when it was carried from the sentence).
    tests: list[tuple[bool, bool, Callable[[SheetFigure], bool], FigureIssue, str]] = [
        (
            not context.sensitivity,
            True,
            lambda f: not f.sensitivity,
            FigureIssue.WRONG_METRIC,
            "is a cell of a sensitivity table, not a value of the model",
        ),
        (
            not context.alternative,
            True,
            lambda f: not f.alternative,
            FigureIssue.WRONG_MODEL,
            "is the discounted cash flow on an alternative free cash flow base, shown for "
            "comparison only, not its value",
        ),
        (
            context.dcf_base is not None,
            context.dcf_base_named,
            lambda f: f.dcf_base is None or f.dcf_base is context.dcf_base,
            FigureIssue.WRONG_MODEL,
            f"is not on the {BASE_NAMES[context.dcf_base].lower()} free cash flow base"
            if context.dcf_base is not None
            else "",
        ),
        (
            context.entity is not None,
            context.entity_named,
            lambda f: f.entity is None or f.entity == context.entity,
            FigureIssue.WRONG_COMPANY,
            f"is not {context.entity}'s",
        ),
        (
            context.scenario is not None,
            context.scenario_named,
            lambda f: f.scenario is None or f.scenario.value == context.scenario,
            FigureIssue.WRONG_SCENARIO,
            f"is not the {context.scenario} case",
        ),
        (
            bool(context.periods),
            True,
            lambda f: _periods_fit(context.periods, f),
            FigureIssue.WRONG_PERIOD,
            "is not for the period named",
        ),
        (
            context.direction is not None,
            True,
            lambda f: f.direction is None or f.direction is context.direction,
            FigureIssue.REVERSED_DIRECTION,
            f"is not {context.direction.value if context.direction else ''} the price",
        ),
    ]
    for applies, named, fits, issue, why in tests:
        if not applies:
            continue
        kept = [f for f in candidates if fits(f)]
        if not kept and named:
            return _misattributed(claim, issue, why, candidates)
        candidates = kept or candidates
    return None


def check_figures(answer: str, sheet: FactSheet, question: str = "") -> list[FigureCheck]:
    """Every figure in ``answer`` that is not in the facts, or that its words attach to
    something else than the facts do, in order, once each."""
    claims = _claims(answer)
    contexts = _contexts(answer, claims, sheet.entities)
    written_in_sheet = _claims(sheet.text)
    asked = _claims(question)
    symbol = sheet.entities[0] if sheet.entities else "this company"
    checks: list[FigureCheck] = []
    for claim in claims:
        if claim.is_count:
            continue
        check = _check(
            claim,
            contexts[claim.start],
            sheet=sheet,
            written_in_sheet=written_in_sheet,
            asked=asked,
            symbol=symbol,
        )
        if check is not None and (check.figure, check.issue) not in {
            (c.figure, c.issue) for c in checks
        }:
            checks.append(check)
    return checks


def _check(
    claim: _Claim,
    context: _Context,
    *,
    sheet: FactSheet,
    written_in_sheet: list[_Claim],
    asked: list[_Claim],
    symbol: str,
) -> FigureCheck | None:
    same_value = [f for f in sheet.figures if claim.rounds_from(f.value)]
    found = [f for f in same_value if f.unit in _FITS[claim.kind]]
    if found:
        return _attribution(claim, context, found)
    if any(claim.rounds_from(q.value) and _kinds_fit(claim.kind, q.kind) for q in asked):
        return FigureCheck(
            claim.written,
            FigureIssue.FROM_QUESTION,
            f"{claim.written} comes from the question, not from Finura's data; it was not checked.",
        )
    # A figure written with decimals in another unit is the same number misread ("8.63x" for
    # a yield of 8.63%); a whole number in another unit is more likely a coincidence.
    if same_value and claim.kind is not _Kind.PLAIN and claim.step < 1:
        return _misattributed(
            claim, FigureIssue.WRONG_METRIC, f"is written as {_KIND_NAMES[claim.kind]}", same_value
        )
    if any(claim.rounds_from(w.value) and _kinds_fit(claim.kind, w.kind) for w in written_in_sheet):
        return None  # in the sheet's own words (a note, a count), so not indexed
    return FigureCheck(
        claim.written,
        FigureIssue.UNSUPPORTED,
        f"{claim.written} is not in Finura's data for {symbol}"
        + ("; it looks worked out by the model." if context.worked_out else "."),
        number=claim.number,
    )


def unsupported_figures(checks: Sequence[FigureCheck]) -> list[str]:
    """The numbers the facts do not contain, once each, as the field has always listed them."""
    numbers = [check.number for check in checks if check.issue is FigureIssue.UNSUPPORTED]
    return list(dict.fromkeys(numbers))
