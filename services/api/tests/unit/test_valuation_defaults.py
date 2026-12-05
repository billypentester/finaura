"""Market-based default assumptions, on in-memory dividend analyses (synthetic values)."""

from decimal import Decimal

import pytest

from finura.core.errors import DomainValidationError
from finura.valuation.defaults import (
    DEFAULTS_VERSION,
    EQUITY_RISK_PREMIUM,
    RISK_FREE_RATE,
    average_payout,
    market_defaults,
)
from tests.unit.test_dividend_analysis import declared, eps, paid, run

# Final dividends in March, one per year: FY2022 to FY2025.
DIVIDENDS = [
    paid("2023-03-20", "4"),
    paid("2024-03-20", "6"),
    paid("2025-03-20", "9"),
    paid("2026-03-20", "12"),
]
DECLARED = [declared(2022, "40"), declared(2023, "60"), declared(2024, "90"), declared(2025, "120")]


def test_payout_is_the_average_of_the_last_three_years_that_have_one() -> None:
    analysis = run(
        DIVIDENDS,
        DECLARED,
        eps(2022, "4"),  # 100%: older than the last three
        eps(2023, "20"),  # 30%
        eps(2024, "18"),  # 50%
        eps(2025, "30"),  # 40%
    )
    assert average_payout(analysis) == (Decimal("0.4000"), ["FY2023", "FY2024", "FY2025"])


def test_payout_above_earnings_is_capped_at_all_of_them() -> None:
    analysis = run(DIVIDENDS, DECLARED, eps(2025, "6"))  # 200%
    assert average_payout(analysis) == (Decimal(1), ["FY2025"])


def test_without_any_payout_there_are_no_defaults() -> None:
    with pytest.raises(DomainValidationError, match="Valuation tab"):
        average_payout(run(DIVIDENDS, DECLARED))


def test_the_defaults_and_their_note() -> None:
    request = market_defaults(run(DIVIDENDS, DECLARED, eps(2024, "18"), eps(2025, "30")))
    base, bear, bull = request.scenarios.base, request.scenarios.bear, request.scenarios.bull
    assert bear is not None
    assert bull is not None
    assert request.forecast_years == 5
    assert base.cost_of_equity == RISK_FREE_RATE + EQUITY_RISK_PREMIUM == Decimal("0.1885")
    assert (bear.cost_of_equity, bull.cost_of_equity) == (Decimal("0.2085"), Decimal("0.1685"))
    assert [s.growth_rate for s in (bear, base, bull)] == [
        Decimal("0.04"),
        Decimal("0.08"),
        Decimal("0.12"),
    ]
    assert [s.terminal_growth_rate for s in (bear, base, bull)] == [
        Decimal("0.04"),
        Decimal("0.05"),
        Decimal("0.06"),
    ]
    assert {s.payout_ratio for s in (bear, base, bull)} == {Decimal("0.4500")}
    assert request.note is not None
    assert DEFAULTS_VERSION in request.note
    assert "the average of FY2024, FY2025" in request.note
    # The request is what the API returns and the web form posts back unchanged.
    assert request.to_assumptions().scenarios.keys() == {"bear", "base", "bull"}
