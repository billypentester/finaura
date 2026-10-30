import uuid

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from finura.companies.models import Company, CompanyAlias
from finura.companies.reference_data import COMPANIES
from finura.core.errors import (
    ConflictError,
    DomainValidationError,
    InvalidStateTransitionError,
    NotFoundError,
)
from finura.db.seed import seed_reference_data
from finura.evidence.enums import EvidenceStatus
from finura.financials.service import change_fact_status, record_fact
from finura.research.service import (
    RunFailure,
    create_run,
    request_cancellation,
    transition_run,
)
from finura.research.state import RunStatus
from tests.factories import company, fact_payload, fixture_document

pytestmark = pytest.mark.integration

ACTOR = "test:suite"


# --- reference data ---------------------------------------------------------


def test_seeding_twice_does_not_duplicate_rows(db_session: Session) -> None:
    seed_reference_data(db_session)
    seed_reference_data(db_session)
    assert db_session.scalar(select(func.count()).select_from(Company)) == len(COMPANIES)
    assert db_session.scalar(select(func.count()).select_from(CompanyAlias)) == sum(
        len(c.aliases) for c in COMPANIES
    )


# --- financial facts --------------------------------------------------------


def _recorded_fact(session: Session) -> uuid.UUID:
    ffc = company(session)
    document = fixture_document(session, ffc.id)
    payload = fact_payload(company_id=ffc.id, source_document_id=document.id)
    return record_fact(session, payload, actor=ACTOR).id


def test_recorded_fact_starts_provisional_with_history(seeded_session: Session) -> None:
    ffc = company(seeded_session)
    document = fixture_document(seeded_session, ffc.id)
    payload = fact_payload(company_id=ffc.id, source_document_id=document.id)

    fact = record_fact(seeded_session, payload, actor=ACTOR)

    assert fact.validation_status is EvidenceStatus.PROVISIONAL
    assert fact.normalized_value == payload.normalized_value
    assert [(e.from_status, e.to_status) for e in fact.verification_events] == [
        (None, EvidenceStatus.PROVISIONAL)
    ]


def test_duplicate_fact_raises_conflict_and_keeps_session_usable(
    seeded_session: Session,
) -> None:
    ffc = company(seeded_session)
    document = fixture_document(seeded_session, ffc.id)
    payload = fact_payload(company_id=ffc.id, source_document_id=document.id)
    record_fact(seeded_session, payload, actor=ACTOR)

    with pytest.raises(ConflictError):
        record_fact(seeded_session, payload, actor=ACTOR)

    # The savepoint rollback leaves the outer transaction intact.
    assert seeded_session.scalar(select(func.count()).select_from(Company)) == len(COMPANIES)


def test_fact_for_missing_document_is_a_validation_error_not_a_duplicate(
    seeded_session: Session,
) -> None:
    payload = fact_payload(company_id=company(seeded_session).id, source_document_id=uuid.uuid4())
    with pytest.raises(DomainValidationError):
        record_fact(seeded_session, payload, actor=ACTOR)


def test_status_change_is_recorded_in_history(seeded_session: Session) -> None:
    fact_id = _recorded_fact(seeded_session)

    fact = change_fact_status(
        seeded_session, fact_id, EvidenceStatus.VERIFIED, reason="reconciled", actor=ACTOR
    )

    assert fact.validation_status is EvidenceStatus.VERIFIED
    assert [(e.from_status, e.to_status) for e in fact.verification_events] == [
        (None, EvidenceStatus.PROVISIONAL),
        (EvidenceStatus.PROVISIONAL, EvidenceStatus.VERIFIED),
    ]


def test_rejected_fact_cannot_be_verified_directly(seeded_session: Session) -> None:
    fact_id = _recorded_fact(seeded_session)
    change_fact_status(
        seeded_session, fact_id, EvidenceStatus.REJECTED, reason="wrong scope", actor=ACTOR
    )

    with pytest.raises(InvalidStateTransitionError):
        change_fact_status(
            seeded_session, fact_id, EvidenceStatus.VERIFIED, reason="retry", actor=ACTOR
        )


def test_status_change_requires_reason(seeded_session: Session) -> None:
    fact_id = _recorded_fact(seeded_session)
    with pytest.raises(DomainValidationError):
        change_fact_status(
            seeded_session, fact_id, EvidenceStatus.VERIFIED, reason=" ", actor=ACTOR
        )


def test_status_change_on_unknown_fact_raises_not_found(seeded_session: Session) -> None:
    with pytest.raises(NotFoundError):
        change_fact_status(
            seeded_session, uuid.uuid4(), EvidenceStatus.VERIFIED, reason="x", actor=ACTOR
        )


# --- research runs ----------------------------------------------------------


def test_new_run_is_queued(seeded_session: Session) -> None:
    run = create_run(
        seeded_session, request_text="Analyze FFC", company_id=company(seeded_session).id
    )
    assert run.status is RunStatus.QUEUED
    assert run.attempt == 0
    assert run.finished_at is None


def test_repeated_idempotency_key_returns_the_same_run(seeded_session: Session) -> None:
    first = create_run(seeded_session, request_text="Analyze FFC", idempotency_key="key-1")
    second = create_run(seeded_session, request_text="Analyze FFC", idempotency_key="key-1")
    assert first.id == second.id


def test_idempotency_key_reuse_for_different_request_conflicts(seeded_session: Session) -> None:
    create_run(seeded_session, request_text="Analyze FFC", idempotency_key="key-2")
    with pytest.raises(ConflictError):
        create_run(seeded_session, request_text="Analyze EFERT", idempotency_key="key-2")


def test_blank_request_is_rejected(seeded_session: Session) -> None:
    with pytest.raises(DomainValidationError):
        create_run(seeded_session, request_text="   ")


def test_run_lifecycle_to_completion(seeded_session: Session) -> None:
    run = create_run(seeded_session, request_text="Analyze FFC")

    transition_run(seeded_session, run.id, RunStatus.RUNNING, step="resolve_company")
    assert run.attempt == 1
    assert run.started_at is not None

    transition_run(seeded_session, run.id, RunStatus.COMPLETED, step="persist")
    assert run.status is RunStatus.COMPLETED
    assert run.finished_at is not None


def test_failed_run_requires_failure_details(seeded_session: Session) -> None:
    run = create_run(seeded_session, request_text="Analyze FFC")
    transition_run(seeded_session, run.id, RunStatus.RUNNING)
    with pytest.raises(DomainValidationError):
        transition_run(seeded_session, run.id, RunStatus.FAILED)


def test_failed_run_can_be_retried_and_error_is_cleared(seeded_session: Session) -> None:
    run = create_run(seeded_session, request_text="Analyze FFC")
    transition_run(seeded_session, run.id, RunStatus.RUNNING)
    transition_run(
        seeded_session,
        run.id,
        RunStatus.FAILED,
        failure=RunFailure(code="source_unavailable", message="The source could not be reached."),
    )
    assert run.error_code == "source_unavailable"

    transition_run(seeded_session, run.id, RunStatus.QUEUED)
    transition_run(seeded_session, run.id, RunStatus.RUNNING)
    assert run.error_code is None
    assert run.attempt == 2


def test_completed_with_warnings_requires_a_warning(seeded_session: Session) -> None:
    run = create_run(seeded_session, request_text="Analyze FFC")
    transition_run(seeded_session, run.id, RunStatus.RUNNING)
    with pytest.raises(DomainValidationError):
        transition_run(seeded_session, run.id, RunStatus.COMPLETED_WITH_WARNINGS)

    transition_run(
        seeded_session,
        run.id,
        RunStatus.COMPLETED_WITH_WARNINGS,
        warnings=["Market price unavailable; valuation multiples not calculated."],
    )
    assert run.warnings == ["Market price unavailable; valuation multiples not calculated."]


def test_terminal_run_cannot_restart(seeded_session: Session) -> None:
    run = create_run(seeded_session, request_text="Analyze FFC")
    transition_run(seeded_session, run.id, RunStatus.RUNNING)
    transition_run(seeded_session, run.id, RunStatus.COMPLETED)
    with pytest.raises(InvalidStateTransitionError):
        transition_run(seeded_session, run.id, RunStatus.RUNNING)


def test_cancellation_is_idempotent(seeded_session: Session) -> None:
    run = create_run(seeded_session, request_text="Analyze FFC")
    request_cancellation(seeded_session, run.id)
    request_cancellation(seeded_session, run.id)
    assert run.status is RunStatus.CANCELLED
    assert run.finished_at is not None


def test_completed_run_cannot_be_cancelled(seeded_session: Session) -> None:
    run = create_run(seeded_session, request_text="Analyze FFC")
    transition_run(seeded_session, run.id, RunStatus.RUNNING)
    transition_run(seeded_session, run.id, RunStatus.COMPLETED)
    with pytest.raises(InvalidStateTransitionError):
        request_cancellation(seeded_session, run.id)
