"""Finds figures in an answer that the fact sheet does not contain.

A figure is supported when some number in the fact sheet (or the question)
rounds to it at the precision the answer wrote it with: "19.98%" and "20%" are
both supported by 19.98. Amounts written in billions are compared in millions,
as the sheet writes them. Dates, labels such as FY2025 or Q3, and small whole
numbers (counts like "5 years") are not checked. Anything else, including a
figure the model worked out itself, is reported as unsupported: Finura shows
it, marked, rather than trusting it.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal

SMALL_COUNT = 12
_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
# Not part of a word (FY2025, Q3, H1) or of a longer number.
_NUMBER = re.compile(
    r"(?<![\w.,])(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?(?![\w,]*\d)"
    r"(\s*(?:bn|billion|trillion|tn)\b)?",
    re.IGNORECASE,
)
_SCALE = {"bn": 1_000, "billion": 1_000, "trillion": 1_000_000, "tn": 1_000_000}


@dataclass(frozen=True)
class _Figure:
    written: str
    value: Decimal
    """In the sheet's units (millions for amounts written in billions)."""
    step: Decimal
    """The precision it was written to, in the same units."""


def _figures(text: str) -> Iterable[_Figure]:
    for match in _NUMBER.finditer(_DATE.sub(" ", text)):
        whole, fraction, scale = match.groups()
        written = Decimal((whole + (fraction or "")).replace(",", ""))
        exponent = written.as_tuple().exponent
        step = Decimal(1).scaleb(exponent if isinstance(exponent, int) else 0)
        factor = _SCALE[scale.strip().lower()] if scale else 1
        yield _Figure(match.group(0).strip(), written * factor, step * factor)


def _supported(figure: _Figure, known: set[Decimal]) -> bool:
    size = abs(figure.value)
    return any((value / figure.step).quantize(Decimal(1)) * figure.step == size for value in known)


def unsupported_figures(answer: str, *sources: str) -> list[str]:
    """Figures in ``answer`` that no number in ``sources`` supports, in order, once each."""
    known = {abs(figure.value) for source in sources for figure in _figures(source)}
    found: list[str] = []
    for figure in _figures(answer):
        is_count = figure.step == 1 and figure.value <= SMALL_COUNT and "," not in figure.written
        if is_count or figure.written in found or _supported(figure, known):
            continue
        found.append(figure.written)
    return found
