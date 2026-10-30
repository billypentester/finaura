"""Parsing numbers exactly as financial statements print them."""

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from finura.financials.schemas import TransformationStep

_GROUPED = re.compile(r"^\d{1,3}(?:,\d{3})+(?:\.\d+)?$")
_PLAIN = re.compile(r"^\d+(?:\.\d+)?$")
_DASH = re.compile(r"^[-\u2013\u2014]+$")


class NumberFormatError(ValueError):
    pass


@dataclass(frozen=True)
class ParsedNumber:
    value: Decimal
    steps: tuple[TransformationStep, ...]
    is_dash: bool = False


def parse_reported_number(text: str) -> ParsedNumber:
    """Parse ``1,234``, ``(1,234)``, ``-1,234``, ``12.34`` or a dash (nil).

    Thousands separators must follow standard three-digit grouping; anything
    else (``1,23,456``, stray characters) is refused rather than guessed.
    """
    raw = text.strip()
    if _DASH.match(raw):
        return ParsedNumber(
            Decimal(0),
            (
                TransformationStep(
                    operation="dash_as_zero",
                    description=f"'{raw}' is the statement convention for nil and was read as 0",
                ),
            ),
            is_dash=True,
        )

    steps: list[TransformationStep] = []
    negative = False
    body = raw
    if body.startswith("(") and body.endswith(")"):
        negative, body = True, body[1:-1]
        steps.append(
            TransformationStep(operation="parentheses_negative", description="(x) read as -x")
        )
    elif body.startswith("-"):
        negative, body = True, body[1:]

    if _GROUPED.match(body):
        steps.append(
            TransformationStep(
                operation="remove_thousands_separators", description="removed ',' separators"
            )
        )
        body = body.replace(",", "")
    elif not _PLAIN.match(body):
        raise NumberFormatError(f"'{raw}' is not a recognised number format")

    try:
        value = Decimal(body)
    except InvalidOperation as exc:  # pragma: no cover - guarded by the patterns above
        raise NumberFormatError(f"'{raw}' is not a number") from exc
    return ParsedNumber(-value if negative else value, tuple(steps))
