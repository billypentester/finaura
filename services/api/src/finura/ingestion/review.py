"""Reviewer decisions on candidate facts.

Approval is the only path from a candidate to a ``financial_facts`` row. It
requires an undecided candidate with no error-severity issues, an explicit
acknowledgement of any warnings, and a note; the resulting fact carries the
candidate's full provenance and a verification history naming the reviewer.
"""

import uuid
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from finura.core.errors import DomainValidationError, InvalidStateTransitionError, NotFoundError
from finura.db.base import utc_now
from finura.evidence.enums import EvidenceStatus
from finura.evidence.models import SourceDocument
from finura.financials.service import change_fact_status, record_fact
from finura.ingestion.conflicts import candidate_identity, refresh_conflicts
from finura.ingestion.models import (
    FINAL_STATUSES,
    CandidateFact,
    CandidateReviewEvent,
    CandidateStatus,
    ReviewAction,
)
from finura.validation.candidates import to_fact_create
from finura.validation.issues import Issue, Severity


def get_candidate(
    session: Session, candidate_id: uuid.UUID, *, lock: bool = False
) -> CandidateFact:
    statement = select(CandidateFact).where(CandidateFact.id == candidate_id)
    candidate = session.scalar(statement.with_for_update() if lock else statement)
    if candidate is None:
        raise NotFoundError("candidate fact not found", context={"candidate_id": str(candidate_id)})
    return candidate


def _require_undecided(candidate: CandidateFact) -> None:
    if candidate.status in FINAL_STATUSES:
        raise InvalidStateTransitionError(
            f"candidate was already {candidate.status.value}",
            context={"candidate_id": str(candidate.id)},
        )


def _require_note(note: str, what: str) -> str:
    cleaned = note.strip()
    if not cleaned:
        raise DomainValidationError(f"a {what} is required")
    return cleaned


def evidence_snapshot(session: Session, candidate: CandidateFact) -> dict[str, Any]:
    """What a decision was based on, recorded with the decision itself."""
    document = session.get_one(SourceDocument, candidate.document_id)

    def text(value: object) -> str | None:
        return None if value is None else str(value)

    return {
        "document_id": str(document.id),
        "document_title": document.title,
        "document_sha256": document.content_sha256,
        "job_id": str(candidate.job_id),
        "page_number": candidate.page_number,
        "table_reference": candidate.table_reference,
        "line_text": candidate.line_text,
        "column_header": candidate.column_header,
        "original_label": candidate.original_label,
        "original_value": candidate.original_value,
        "concept": candidate.concept,
        "normalized_value": text(candidate.normalized_value),
        "currency": candidate.currency,
        "unit": text(candidate.unit),
        "statement_type": text(candidate.statement_type),
        "statement_scope": text(candidate.statement_scope),
        "period_type": text(candidate.period_type),
        "period_start": text(candidate.period_start),
        "period_end": text(candidate.period_end),
        "issue_codes": sorted({i["code"] for i in candidate.issues}),
        "approved_fact_id": text(candidate.approved_fact_id),
    }


def _decide(
    session: Session,
    candidate: CandidateFact,
    status: CandidateStatus,
    action: ReviewAction,
    *,
    actor: str,
    note: str,
    batch_id: uuid.UUID | None,
) -> None:
    previous = candidate.status
    candidate.status = status
    candidate.reviewed_by = actor
    candidate.reviewed_at = utc_now()
    candidate.review_note = note
    candidate.review_events.append(
        CandidateReviewEvent(
            action=action,
            from_status=previous,
            to_status=status,
            actor=actor,
            note=note,
            batch_id=batch_id,
            evidence=evidence_snapshot(session, candidate),
        )
    )


def approve_candidate(
    session: Session,
    candidate_id: uuid.UUID,
    *,
    actor: str,
    note: str,
    acknowledge_warnings: bool,
    batch_id: uuid.UUID | None = None,
) -> CandidateFact:
    note = _require_note(note, "review note")
    candidate = get_candidate(session, candidate_id, lock=True)
    _require_undecided(candidate)

    identity = candidate_identity(candidate)
    if identity is not None:
        # Evidence may have changed since extraction (e.g. another approval).
        refresh_conflicts(
            session, candidate.company_id, [identity], actor=actor, reason="approval requested"
        )
    issues = [Issue.from_json(i) for i in candidate.issues]
    errors = [i for i in issues if i.severity is Severity.ERROR]
    if candidate.status is CandidateStatus.BLOCKED or errors:
        raise InvalidStateTransitionError(
            "candidate has blocking issues and can only be rejected: "
            + ", ".join(sorted({i.code for i in errors})),
            context={"candidate_id": str(candidate.id)},
        )
    warnings = sorted({i.code for i in issues if i.severity is Severity.WARNING})
    if warnings and not acknowledge_warnings:
        raise DomainValidationError(
            "candidate has warnings that must be acknowledged to approve: " + ", ".join(warnings)
        )

    try:
        payload = to_fact_create(candidate, candidate.company_id, candidate.document_id)
    except ValidationError as exc:
        raise DomainValidationError(
            "candidate does not satisfy the financial-fact contract",
            context={"errors": exc.errors()},
        ) from exc
    fact = record_fact(session, payload, actor=actor)
    acknowledged = f" (acknowledged warnings: {', '.join(warnings)})" if warnings else ""
    in_batch = f" in review batch {batch_id}" if batch_id else ""
    change_fact_status(
        session,
        fact.id,
        EvidenceStatus.VERIFIED,
        reason=f"approved on review of candidate {candidate.id}{in_batch}: {note}{acknowledged}",
        actor=actor,
    )
    candidate.approved_fact_id = fact.id
    _decide(
        session,
        candidate,
        CandidateStatus.APPROVED,
        ReviewAction.APPROVED,
        actor=actor,
        note=note,
        batch_id=batch_id,
    )
    session.flush()
    if identity is not None:
        refresh_conflicts(
            session,
            candidate.company_id,
            [identity],
            actor=actor,
            reason=f"candidate {candidate.id} was approved",
        )
    return candidate


def reject_candidate(
    session: Session,
    candidate_id: uuid.UUID,
    *,
    actor: str,
    reason: str,
    batch_id: uuid.UUID | None = None,
) -> CandidateFact:
    reason = _require_note(reason, "rejection reason")
    candidate = get_candidate(session, candidate_id, lock=True)
    _require_undecided(candidate)
    _decide(
        session,
        candidate,
        CandidateStatus.REJECTED,
        ReviewAction.REJECTED,
        actor=actor,
        note=reason,
        batch_id=batch_id,
    )
    session.flush()
    identity = candidate_identity(candidate)
    if identity is not None:
        refresh_conflicts(
            session,
            candidate.company_id,
            [identity],
            actor=actor,
            reason=f"candidate {candidate.id} was rejected",
        )
    return candidate
