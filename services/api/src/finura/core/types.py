"""Shared Pydantic field types."""

from decimal import Decimal
from typing import Annotated

from pydantic import AfterValidator, BeforeValidator


def _reject_float(value: object) -> object:
    # Binary floats cannot represent most decimal fractions exactly; accepting them
    # would silently corrupt reported financial values before any calculation runs.
    if isinstance(value, float):
        # Pydantic only turns ValueError into a validation error, so not TypeError.
        raise ValueError(  # noqa: TRY004
            "financial values must be given as Decimal, int or string, not float"
        )
    return value


def _require_finite(value: Decimal) -> Decimal:
    if not value.is_finite():
        raise ValueError("financial values must be finite")
    return value


FinancialDecimal = Annotated[
    Decimal, BeforeValidator(_reject_float), AfterValidator(_require_finite)
]
"""An exact decimal that refuses float input, NaN and infinity."""
