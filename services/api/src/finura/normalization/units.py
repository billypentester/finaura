"""Currency and scale from printed unit declarations."""

import re
from dataclasses import dataclass
from decimal import Decimal

_CURRENCY = re.compile(r"\b(?:rupees|rs|pkr)\b", re.I)
_SCALES: tuple[tuple[re.Pattern[str], Decimal], ...] = (
    (re.compile(r"(?<!\d)'?\s*000\b|\bthousands?\b", re.I), Decimal(1000)),
    (re.compile(r"\bmillions?\b|\bmn\b", re.I), Decimal(1_000_000)),
    (re.compile(r"\bbillions?\b", re.I), Decimal(1_000_000_000)),
)


@dataclass(frozen=True)
class Unit:
    currency: str
    scale: Decimal


def parse_unit_declaration(text: str | None) -> Unit | None:
    """``Rupees in thousand`` -> PKR x 1000; ``(Rupees)`` -> PKR x 1; else ``None``."""
    if not text or not _CURRENCY.search(text):
        return None
    scales = {scale for pattern, scale in _SCALES if pattern.search(text)}
    if len(scales) > 1:
        return None
    return Unit(currency="PKR", scale=scales.pop() if scales else Decimal(1))


def row_currency_marker(label: str) -> Unit | None:
    """A unit printed on the row itself, e.g. ``Earnings per share (Rupees)``."""
    for match in re.finditer(r"\(([^)]*)\)", label):
        unit = parse_unit_declaration(match.group(1))
        if unit is not None:
            return unit
    return None
