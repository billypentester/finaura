"""Which statement scope a brief uses when none is asked for."""

from datetime import date

from finura.briefs.service import VerifiedScope, preferred_scope
from finura.financials.enums import StatementScope

CONSOLIDATED, UNCONSOLIDATED = StatementScope.CONSOLIDATED, StatementScope.UNCONSOLIDATED
SEP_2026 = date(2026, 9, 30)


def test_the_scope_whose_verified_facts_reach_the_latest_period() -> None:
    # More standalone facts, but they stop a year earlier (FFC on 2026-12-05).
    assert (
        preferred_scope(
            {
                CONSOLIDATED: VerifiedScope(998, SEP_2026),
                UNCONSOLIDATED: VerifiedScope(1243, date(2025, 12, 31)),
            }
        )
        is CONSOLIDATED
    )
    assert (
        preferred_scope(
            {
                CONSOLIDATED: VerifiedScope(40, date(2026, 6, 30)),
                UNCONSOLIDATED: VerifiedScope(3, SEP_2026),
            }
        )
        is UNCONSOLIDATED
    )


def test_then_more_verified_facts_and_consolidated_when_equal() -> None:
    assert (
        preferred_scope(
            {
                CONSOLIDATED: VerifiedScope(140, SEP_2026),
                UNCONSOLIDATED: VerifiedScope(679, SEP_2026),
            }
        )
        is UNCONSOLIDATED
    )
    assert (
        preferred_scope(
            {CONSOLIDATED: VerifiedScope(5, SEP_2026), UNCONSOLIDATED: VerifiedScope(5, SEP_2026)}
        )
        is CONSOLIDATED
    )
    assert (
        preferred_scope(
            {CONSOLIDATED: VerifiedScope(0, None), UNCONSOLIDATED: VerifiedScope(0, None)}
        )
        is CONSOLIDATED
    )
