"""The corroboration policy's rules, on in-memory candidates (no database)."""

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import pytest

from finura.financials.enums import FactUnit, PeriodType, StatementScope, StatementType
from finura.ingestion.auto_approval import (
    ALLOWED_WARNINGS,
    Evaluation,
    Evidence,
    FindingCode,
    Reading,
    accepted_warnings,
    approval_note,
    assess,
)
from finura.ingestion.conflicts import candidate_identity
from finura.ingestion.models import CandidateFact, CandidateStatus
from finura.observations.service import ExternalCheck
from finura.observations.types import CheckStatus as ExternalCheckStatus

THIS_DOCUMENT = uuid.uuid4()
OTHER_DOCUMENT = uuid.uuid4()
THIRD_DOCUMENT = uuid.uuid4()
CONSOLIDATED = StatementScope.CONSOLIDATED

Q1 = (date(2026, 1, 1), date(2026, 3, 31))
Q2 = (date(2026, 4, 1), date(2026, 6, 30))
H1 = (date(2026, 1, 1), date(2026, 6, 30))


def _candidate(
    *,
    value: str = "1000000",
    concept: str = "total_assets",
    statement_type: StatementType = StatementType.FINANCIAL_POSITION,
    period: tuple[date, date] | None = None,
    period_type: PeriodType | None = None,
    unit: FactUnit = FactUnit.MONETARY,
    issues: list[tuple[str, str]] | None = None,
    status: CandidateStatus = CandidateStatus.PENDING_REVIEW,
    document_id: uuid.UUID = THIS_DOCUMENT,
) -> CandidateFact:
    start, end = period if period else (None, date(2025, 12, 31))
    return CandidateFact(
        id=uuid.uuid4(),
        job_id=uuid.uuid4(),
        document_id=document_id,
        company_id=uuid.uuid4(),
        page_number=5,
        line_text="",
        column_header="",
        original_label=concept,
        original_value=value,
        concept=concept,
        normalized_value=Decimal(value),
        currency="PKR" if unit is FactUnit.MONETARY else None,
        unit=unit,
        statement_type=statement_type,
        statement_scope=CONSOLIDATED,
        period_type=period_type or (PeriodType.INSTANT if start is None else PeriodType.QUARTER),
        period_start=start,
        period_end=end,
        issues=[
            {"code": code, "severity": severity, "message": code}
            for code, severity in (issues or [])
        ],
        status=status,
    )


def _reading(
    candidate: CandidateFact,
    *,
    value: str | None = None,
    document_id: uuid.UUID = OTHER_DOCUMENT,
    is_fact: bool = False,
    corroborates: bool = True,
    where: str = "'Other report' page 7",
    period: tuple[date, date] | None = None,
    period_type: PeriodType | None = None,
) -> Reading:
    identity = candidate_identity(candidate)
    assert identity is not None
    if period is not None:
        identity = (*identity[:3], period_type or PeriodType.QUARTER, period[0], period[1])
    return Reading(
        identity=identity,
        value=Decimal(value) if value is not None else Decimal(candidate.original_value),
        document_id=document_id,
        where=where,
        is_fact=is_fact,
        corroborates=corroborates,
        candidate_id=None if is_fact else uuid.uuid4(),
    )


def _vendor(
    status: ExternalCheckStatus,
    value: str = "1000000",
    *,
    source: str = "test_fixture",
    precision: int = 1_000_000,
    difference: int = 0,
    scope: StatementScope | None = CONSOLIDATED,
) -> ExternalCheck:
    return ExternalCheck(
        source=source,
        attribution=None,
        label="Total assets",
        fiscal_label="FY2025",
        value=Decimal(value),
        precision=Decimal(precision),
        status=status,
        difference=Decimal(difference),
        note=None,
        retrieved_at=datetime(2026, 11, 1, tzinfo=UTC),
        source_url="https://example.invalid",
        source_scope=scope,
    )


def _in_thousands(candidate: CandidateFact) -> CandidateFact:
    """The candidate as a statement in thousands prints it: "1,000" for 1,000,000."""
    candidate.original_value = "1,000"
    candidate.original_scale = Decimal(1000)
    return candidate


def _full_precision(**overrides: Any) -> ExternalCheck:
    return _vendor(
        ExternalCheckStatus.AGREES, **{"source": "scstrade", "precision": 1000, **overrides}
    )


def _assess(
    candidate: CandidateFact,
    readings: list[Reading] | None = None,
    *,
    reconciliations: list[dict[str, Any]] | None = None,
    vendor: list[ExternalCheck] | None = None,
    accepted: frozenset[str] = ALLOWED_WARNINGS,
) -> Evaluation:
    return assess(
        candidate,
        where="'This report' page 5",
        evidence=Evidence(readings or []),
        reconciliations=reconciliations or [],
        vendor_checks=vendor or [],
        accepted=accepted,
    )


def _codes(evaluation: Evaluation) -> set[FindingCode]:
    return {f.code for f in evaluation.reasons}


# --- same value -------------------------------------------------------------------


def test_same_value_in_another_document_corroborates() -> None:
    candidate = _candidate()
    evaluation = _assess(candidate, [_reading(candidate)])
    assert evaluation.eligible
    assert [(f.code, f.message) for f in evaluation.corroborations] == [
        (FindingCode.SAME_VALUE, "the same value in 'Other report' page 7")
    ]


def test_same_value_in_a_verified_fact_corroborates() -> None:
    candidate = _candidate()
    fact = _reading(candidate, is_fact=True, where="the verified fact from 'Q1' page 3")
    assert _assess(candidate, [fact]).eligible


def test_the_same_document_does_not_corroborate() -> None:
    candidate = _candidate()
    evaluation = _assess(candidate, [_reading(candidate, document_id=THIS_DOCUMENT)])
    assert _codes(evaluation) == {FindingCode.NO_CORROBORATION}


def test_a_reading_that_cannot_corroborate_does_not() -> None:
    # A blocked candidate or an unverified fact elsewhere: it may only count against.
    candidate = _candidate()
    evaluation = _assess(candidate, [_reading(candidate, corroborates=False)])
    assert _codes(evaluation) == {FindingCode.NO_CORROBORATION}


def test_the_candidate_itself_is_not_its_own_corroboration() -> None:
    candidate = _candidate()
    identity = candidate_identity(candidate)
    assert identity is not None
    itself = Reading(
        identity=identity,
        value=Decimal("1000000"),
        document_id=OTHER_DOCUMENT,  # would corroborate if it were another reading
        where="itself",
        is_fact=False,
        corroborates=True,
        candidate_id=candidate.id,
    )
    assert _codes(_assess(candidate, [itself])) == {FindingCode.NO_CORROBORATION}


def test_a_different_period_or_scope_does_not_corroborate() -> None:
    candidate = _candidate()
    other_period = _reading(candidate, period=Q1)
    assert _codes(_assess(candidate, [other_period])) == {FindingCode.NO_CORROBORATION}


# --- disagreements -----------------------------------------------------------------


def test_another_document_with_a_different_value_blocks() -> None:
    candidate = _candidate()
    evaluation = _assess(
        candidate,
        [_reading(candidate, document_id=THIRD_DOCUMENT), _reading(candidate, value="1000001")],
    )
    assert evaluation.corroborations
    assert [(f.code, f.message) for f in evaluation.reasons] == [
        (FindingCode.DOCUMENT_DISAGREES, "'Other report' page 7 states 1,000,001")
    ]


def test_a_blocked_candidate_with_a_different_value_still_blocks() -> None:
    candidate = _candidate()
    evaluation = _assess(
        candidate,
        [
            _reading(candidate, document_id=THIRD_DOCUMENT),
            _reading(candidate, value="999", corroborates=False),
        ],
    )
    assert _codes(evaluation) == {FindingCode.DOCUMENT_DISAGREES}


def test_a_fact_with_a_different_value_blocks() -> None:
    candidate = _candidate()
    evaluation = _assess(
        candidate,
        [
            _reading(candidate, document_id=THIRD_DOCUMENT),
            _reading(candidate, value="5", is_fact=True),
        ],
    )
    assert _codes(evaluation) == {FindingCode.FACT_DISAGREES}


def test_a_differing_vendor_figure_blocks() -> None:
    candidate = _candidate()
    evaluation = _assess(
        candidate,
        [_reading(candidate)],
        vendor=[_vendor(ExternalCheckStatus.DIFFERS, "3000000")] * 2,  # one figure, two names
    )
    assert [(f.code, f.message) for f in evaluation.reasons] == [
        (
            FindingCode.VENDOR_DISAGREES,
            "test_fixture reports 3,000,000 for FY2025 (rounded to 1,000,000)",
        )
    ]


def test_agreement_from_a_vendor_that_rounds_to_millions_never_corroborates() -> None:
    candidate = _in_thousands(_candidate())
    evaluation = _assess(
        candidate,
        vendor=[_vendor(ExternalCheckStatus.AGREES), _vendor(ExternalCheckStatus.OTHER_SCOPE)],
    )
    assert _codes(evaluation) == {FindingCode.NO_CORROBORATION}


def test_an_exact_full_precision_figure_in_the_same_scope_corroborates() -> None:
    candidate = _in_thousands(_candidate())
    evaluation = _assess(candidate, vendor=[_full_precision()])

    assert evaluation.eligible
    assert [(f.code, f.message) for f in evaluation.corroborations] == [
        (
            FindingCode.FULL_PRECISION_SOURCE,
            "scstrade reports the same figure for FY2025 (to 1,000)",
        )
    ]


@pytest.mark.parametrize(
    "check",
    [
        _full_precision(scope=None),  # the source's scope is not known
        _full_precision(scope=StatementScope.UNCONSOLIDATED),
        _full_precision(difference=1000),  # within rounding, but not the same figure
    ],
)
def test_full_precision_figures_that_do_not_corroborate(check: ExternalCheck) -> None:
    assert _codes(_assess(_in_thousands(_candidate()), vendor=[check])) == {
        FindingCode.NO_CORROBORATION
    }


def test_a_source_coarser_than_the_printed_figure_does_not_corroborate() -> None:
    candidate = _candidate()  # printed in rupees
    assert _codes(_assess(candidate, vendor=[_full_precision()])) == {FindingCode.NO_CORROBORATION}


def test_a_full_precision_match_settles_no_warning() -> None:
    candidate = _in_thousands(_candidate(issues=[("scope_inferred", "warning")]))
    evaluation = _assess(candidate, vendor=[_full_precision()])
    assert evaluation.corroborations
    assert _codes(evaluation) == {FindingCode.MANUAL_WARNINGS}


# --- issues and reconciliation -----------------------------------------------------


@pytest.mark.parametrize("code", sorted(ALLOWED_WARNINGS))
def test_allowlisted_warnings_are_accepted(code: str) -> None:
    candidate = _candidate(issues=[(code, "warning")])
    assert _assess(candidate, [_reading(candidate)]).eligible


@pytest.mark.parametrize(
    "code", ["scope_inferred", "subtotal_inferred", "reconciliation_failed", "fiscal_year_mismatch"]
)
def test_other_warnings_need_a_person(code: str) -> None:
    candidate = _candidate(issues=[("ocr_value", "warning"), (code, "warning")])
    evaluation = _assess(candidate, [_reading(candidate)])
    assert [(f.code, f.message) for f in evaluation.reasons] == [
        (FindingCode.MANUAL_WARNINGS, f"has warnings a person must check: {code}")
    ]


def test_errors_are_never_approved() -> None:
    candidate = _candidate(issues=[("conflicting_values", "error")], status=CandidateStatus.BLOCKED)
    assert _codes(_assess(candidate, [_reading(candidate)])) == {FindingCode.ERRORS}


def _check(check: str, scope: str = "consolidated", status: str = "failed") -> dict[str, Any]:
    return {
        "check": check,
        "description": f"{check} holds",
        "scope": scope,
        "period_end": "2025-12-31",
        "status": status,
    }


def test_a_failed_check_on_the_same_statement_and_scope_blocks() -> None:
    candidate = _candidate()
    evaluation = _assess(
        candidate,
        [_reading(candidate)],
        reconciliations=[
            _check("balance_sheet_totals", status="passed"),
            _check("assets_sections"),
        ],
    )
    assert [(f.code, f.message) for f in evaluation.reasons] == [
        (
            FindingCode.NOT_RECONCILED,
            "the statement does not reconcile: assets_sections holds does not hold for 2025-12-31",
        )
    ]


def test_failed_checks_on_other_statements_or_scopes_do_not_block() -> None:
    candidate = _candidate()
    evaluation = _assess(
        candidate,
        [_reading(candidate)],
        reconciliations=[
            _check("cash_movement"),
            _check("gross_profit"),
            _check("balance_sheet_totals", scope="unconsolidated"),
        ],
    )
    assert evaluation.eligible


def test_a_failed_check_of_unknown_statement_blocks_every_statement() -> None:
    candidate = _candidate()
    evaluation = _assess(candidate, [_reading(candidate)], reconciliations=[_check("new_check")])
    assert _codes(evaluation) == {FindingCode.NOT_RECONCILED}


# --- cross-report arithmetic -------------------------------------------------------


def _flow(period: tuple[date, date], value: str, **kw: Any) -> CandidateFact:
    return _candidate(
        concept="revenue",
        statement_type=StatementType.PROFIT_OR_LOSS,
        period=period,
        value=value,
        **kw,
    )


def _flow_reading(
    candidate: CandidateFact, period: tuple[date, date], value: str, **kw: Any
) -> Reading:
    period_type = PeriodType.YEAR_TO_DATE if period == H1 else PeriodType.QUARTER
    return _reading(candidate, period=period, period_type=period_type, value=value, **kw)


@pytest.mark.parametrize(
    ("own", "others"),
    [
        (H1, (Q1, Q2)),  # the combined period
        (Q1, (Q2, H1)),  # the earlier period
        (Q2, (Q1, H1)),  # the later period
    ],
)
def test_cross_report_arithmetic_corroborates_each_term(
    own: tuple[date, date], others: tuple[tuple[date, date], ...]
) -> None:
    values = {Q1: "300", Q2: "700", H1: "1000"}
    # Q1 comes from the Q1 report; Q2 and H1 from the H1 report.
    reports = {Q1: OTHER_DOCUMENT, Q2: THIS_DOCUMENT, H1: THIS_DOCUMENT}
    candidate = _flow(
        own,
        values[own],
        period_type=PeriodType.YEAR_TO_DATE if own == H1 else None,
        document_id=reports[own],
    )
    readings = [
        _flow_reading(candidate, period, values[period], document_id=reports[period])
        for period in others
    ]
    evaluation = _assess(candidate, readings)
    assert evaluation.eligible, evaluation.reasons
    (finding,) = evaluation.corroborations
    assert finding.code is FindingCode.ARITHMETIC
    assert "2026-01-01 to 2026-03-31 300" in finding.message
    assert "= 2026-01-01 to 2026-06-30 1,000" in finding.message
    assert "(this value)" in finding.message


def test_failed_cross_report_arithmetic_blocks() -> None:
    candidate = _flow(Q2, "700")
    evaluation = _assess(
        candidate,
        [
            _flow_reading(candidate, Q1, "300"),
            _flow_reading(candidate, H1, "1001", document_id=THIS_DOCUMENT),
            # Even with another document stating the same Q2 value.
            _flow_reading(candidate, Q2, "700", document_id=THIRD_DOCUMENT),
        ],
    )
    assert _codes(evaluation) == {FindingCode.ARITHMETIC_FAILS}
    assert "does not hold (difference -1)" in evaluation.reasons[0].message


def test_arithmetic_within_one_document_does_not_count() -> None:
    candidate = _flow(Q2, "700")
    evaluation = _assess(
        candidate,
        [
            _flow_reading(candidate, Q1, "300", document_id=THIS_DOCUMENT),
            _flow_reading(candidate, H1, "1001", document_id=THIS_DOCUMENT),
        ],
    )
    assert _codes(evaluation) == {FindingCode.NO_CORROBORATION}


def test_arithmetic_needs_every_term_and_one_value_per_term() -> None:
    candidate = _flow(Q2, "700")
    missing_total = [_flow_reading(candidate, Q1, "300")]
    ambiguous_q1 = [
        _flow_reading(candidate, Q1, "300"),
        _flow_reading(candidate, Q1, "301", document_id=THIRD_DOCUMENT),
        _flow_reading(candidate, H1, "1000", document_id=THIS_DOCUMENT),
    ]
    assert _codes(_assess(candidate, missing_total)) == {FindingCode.NO_CORROBORATION}
    assert _codes(_assess(candidate, ambiguous_q1)) == {FindingCode.NO_CORROBORATION}


def test_arithmetic_ignores_readings_that_cannot_corroborate() -> None:
    candidate = _flow(Q2, "700")
    evaluation = _assess(
        candidate,
        [
            _flow_reading(candidate, Q1, "300", corroborates=False),
            _flow_reading(candidate, H1, "1000", document_id=THIS_DOCUMENT),
        ],
    )
    assert _codes(evaluation) == {FindingCode.NO_CORROBORATION}


def test_per_share_amounts_are_not_added_up() -> None:
    candidate = _flow(Q2, "7", unit=FactUnit.MONETARY_PER_SHARE)
    evaluation = _assess(
        candidate,
        [
            _flow_reading(candidate, Q1, "3"),
            _flow_reading(candidate, H1, "10", document_id=THIS_DOCUMENT),
        ],
    )
    assert _codes(evaluation) == {FindingCode.NO_CORROBORATION}


# --- inferences the owner accepted for a company ------------------------------------


def test_owner_accepted_inferences_are_per_company() -> None:
    assert accepted_warnings("EFERT") == ALLOWED_WARNINGS | {"scope_inferred", "currency_inferred"}
    assert accepted_warnings("OGDC") == ALLOWED_WARNINGS | {"scope_inferred", "scope_single_set"}
    assert accepted_warnings("FFC") == ALLOWED_WARNINGS | {"scope_inferred"}  # since v4
    assert accepted_warnings("PPL") == ALLOWED_WARNINGS  # not decided for PPL
    assert "subtotal_inferred" not in accepted_warnings("EFERT")
    assert "scope_single_set" not in accepted_warnings("FFC")  # since v5, OGDC and MARI only
    assert "unit_inferred" in ALLOWED_WARNINGS  # since v5, confirmed by the exact match


def test_an_accepted_inference_still_needs_corroboration() -> None:
    candidate = _candidate(issues=[("scope_inferred", "warning"), ("currency_inferred", "warning")])
    accepted = accepted_warnings("EFERT")

    assert _codes(_assess(candidate, accepted=accepted)) == {FindingCode.NO_CORROBORATION}
    evaluation = _assess(candidate, [_reading(candidate)], accepted=accepted)
    assert evaluation.eligible
    note = approval_note(evaluation, triggered_by="test")
    assert note.endswith(
        "warnings accepted by the owner for the company: currency_inferred, scope_inferred"
    )


def test_an_inference_accepted_for_one_company_blocks_another() -> None:
    candidate = _candidate(issues=[("currency_inferred", "warning")])
    evaluation = _assess(candidate, [_reading(candidate)], accepted=accepted_warnings("OGDC"))
    assert _codes(evaluation) == {FindingCode.MANUAL_WARNINGS}
