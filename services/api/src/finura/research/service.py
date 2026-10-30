"""Research-run lifecycle.

The orchestrator (Phase 4) drives runs through these functions only, so every
status change is validated against ``RUN_TRANSITIONS`` in one place.
"""

import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from finura.core.errors import (
    ConflictError,
    DomainValidationError,
    InvalidStateTransitionError,
    NotFoundError,
)
from finura.db.base import utc_now
from finura.research.models import ResearchRun
from finura.research.state import TERMINAL_STATUSES, RunStatus, can_transition

PIPELINE_VERSION = "0.1.0"


@dataclass(frozen=True)
class RunFailure:
    """A failure safe to persist and show to the user: no stack traces or secrets."""

    code: str
    message: str


def create_run(
    session: Session,
    *,
    request_text: str,
    company_id: uuid.UUID | None = None,
    idempotency_key: str | None = None,
) -> ResearchRun:
    """Create a queued run, or return the existing run for a repeated idempotency key."""
    if not request_text.strip():
        raise DomainValidationError("request_text must not be empty")
    if idempotency_key is not None:
        existing = session.scalar(
            select(ResearchRun).where(ResearchRun.idempotency_key == idempotency_key)
        )
        if existing is not None:
            return _ensure_same_request(existing, request_text, company_id)

    run = ResearchRun(
        request_text=request_text,
        company_id=company_id,
        idempotency_key=idempotency_key,
        status=RunStatus.QUEUED,
        attempt=0,
        pipeline_version=PIPELINE_VERSION,
        warnings=[],
    )
    try:
        with session.begin_nested():
            session.add(run)
            session.flush()
    except IntegrityError:
        # A concurrent request inserted the same idempotency key first.
        existing = session.scalar(
            select(ResearchRun).where(ResearchRun.idempotency_key == idempotency_key)
        )
        if existing is None:
            raise
        return _ensure_same_request(existing, request_text, company_id)
    return run


def _ensure_same_request(
    run: ResearchRun, request_text: str, company_id: uuid.UUID | None
) -> ResearchRun:
    if run.request_text != request_text or run.company_id != company_id:
        raise ConflictError(
            "idempotency key was already used for a different request",
            context={"run_id": str(run.id)},
        )
    return run


def get_run(session: Session, run_id: uuid.UUID) -> ResearchRun:
    run = session.get(ResearchRun, run_id)
    if run is None:
        raise NotFoundError("research run not found", context={"run_id": str(run_id)})
    return run


def transition_run(
    session: Session,
    run_id: uuid.UUID,
    target: RunStatus,
    *,
    step: str | None = None,
    failure: RunFailure | None = None,
    warnings: list[str] | None = None,
) -> ResearchRun:
    run = session.scalar(select(ResearchRun).where(ResearchRun.id == run_id).with_for_update())
    if run is None:
        raise NotFoundError("research run not found", context={"run_id": str(run_id)})
    if not can_transition(run.status, target):
        raise InvalidStateTransitionError(
            f"cannot move research run from {run.status.value} to {target.value}",
            context={"run_id": str(run_id)},
        )
    if (target is RunStatus.FAILED) != (failure is not None):
        raise DomainValidationError("a failure is required exactly when a run fails")
    if target is RunStatus.COMPLETED_WITH_WARNINGS and not (warnings or run.warnings):
        raise DomainValidationError("completed_with_warnings requires at least one warning")

    now = utc_now()
    if target is RunStatus.RUNNING:
        run.attempt += 1
        run.started_at = run.started_at or now
    if target is RunStatus.QUEUED:
        run.error_code = None
        run.error_message = None
    if failure is not None:
        run.error_code = failure.code
        run.error_message = failure.message
    if warnings:
        run.warnings = [*run.warnings, *warnings]
    if target in TERMINAL_STATUSES:
        run.finished_at = now
    run.current_step = step
    run.status = target
    session.flush()
    return run


def request_cancellation(session: Session, run_id: uuid.UUID) -> ResearchRun:
    """Cancel a run. Cancelling an already-cancelled run is a no-op."""
    run = get_run(session, run_id)
    if run.status is RunStatus.CANCELLED:
        return run
    return transition_run(session, run_id, RunStatus.CANCELLED, step=run.current_step)
