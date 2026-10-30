"""Controlled batch review: preview a filtered set of candidates, then confirm one decision.

Nothing here decides on its own. The flow is:

1. ``create_batch`` (preview): selects the eligible candidates matching the
   filters and stores their ids with a fingerprint of each one's reviewable
   state. No candidate changes.
2. The reviewer inspects the exact items and count.
3. ``apply_batch`` (confirmation): the same reviewer repeats the item count
   and gives a note. Every candidate is locked and compared with its
   fingerprint; if anything changed since the preview, nothing is applied.
   Each item then goes through the normal single-candidate approval or
   rejection, so every existing protection still applies, and each gets its
   own audit event linked to the batch. All in one transaction.

Eligibility (never relaxed by filters):
- approve: ``pending_review`` (no error-severity issues), and every warning is
  one the reviewer explicitly acknowledged for this batch (none by default);
- reject: ``pending_review`` or ``blocked``.
Decided and superseded candidates are never eligible.
"""

import hashlib
import json
import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from finura.companies.service import get_company_by_symbol
from finura.core.config import Settings
from finura.core.errors import (
    ConflictError,
    DomainValidationError,
    FinuraError,
    NotFoundError,
    PermissionDeniedError,
)
from finura.db.base import utc_now
from finura.ingestion import review
from finura.ingestion.models import (
    BatchDecision,
    BatchStatus,
    CandidateFact,
    CandidateReviewEvent,
    CandidateStatus,
    ReviewBatch,
    ReviewBatchItem,
)
from finura.ingestion.schemas import BatchFilters
from finura.validation.issues import Severity

ELIGIBLE_STATUSES: dict[BatchDecision, tuple[CandidateStatus, ...]] = {
    BatchDecision.APPROVE: (CandidateStatus.PENDING_REVIEW,),
    BatchDecision.REJECT: (CandidateStatus.PENDING_REVIEW, CandidateStatus.BLOCKED),
}


class EmptyBatchError(DomainValidationError):
    code = "empty_batch"


class StaleBatchError(ConflictError):
    code = "stale_batch"


class BatchClosedError(ConflictError):
    code = "batch_closed"


def fingerprint(candidate: CandidateFact) -> str:
    """Hash of everything a reviewer decides on; any change makes a preview stale."""
    state = {
        "id": str(candidate.id),
        "status": candidate.status.value,
        "issues": candidate.issues,
        "concept": candidate.concept,
        "original_label": candidate.original_label,
        "original_value": candidate.original_value,
        "original_scale": candidate.original_scale,
        "normalized_value": candidate.normalized_value,
        "currency": candidate.currency,
        "unit": candidate.unit,
        "statement_type": candidate.statement_type,
        "statement_scope": candidate.statement_scope,
        "period_type": candidate.period_type,
        "period_start": candidate.period_start,
        "period_end": candidate.period_end,
        "document_id": str(candidate.document_id),
        "page_number": candidate.page_number,
        "approved_fact_id": candidate.approved_fact_id,
    }
    encoded = json.dumps(state, sort_keys=True, default=str).encode()
    return hashlib.sha256(encoded).hexdigest()


def _warning_codes(candidate: CandidateFact) -> set[str]:
    return {i["code"] for i in candidate.issues if i["severity"] == Severity.WARNING.value}


def _has_errors(candidate: CandidateFact) -> bool:
    return any(i["severity"] == Severity.ERROR.value for i in candidate.issues)


def find_eligible(
    session: Session,
    company_id: uuid.UUID,
    decision: BatchDecision,
    filters: BatchFilters,
    acknowledged: frozenset[str] = frozenset(),
) -> list[CandidateFact]:
    """Candidates a batch with this decision may contain. Read-only."""
    statement = select(CandidateFact).where(
        CandidateFact.company_id == company_id,
        CandidateFact.status.in_(ELIGIBLE_STATUSES[decision]),
    )
    columns: dict[str, Any] = {
        "document_id": CandidateFact.document_id,
        "statement_type": CandidateFact.statement_type,
        "statement_scope": CandidateFact.statement_scope,
        "period_type": CandidateFact.period_type,
        "period_end": CandidateFact.period_end,
        "concept": CandidateFact.concept,
    }
    for name, value in filters.model_dump(exclude_none=True).items():
        statement = statement.where(columns[name] == value)
    candidates = session.scalars(
        statement.order_by(
            CandidateFact.document_id,
            CandidateFact.page_number,
            CandidateFact.created_at,
            CandidateFact.id,
        )
    ).all()
    if decision is BatchDecision.REJECT:
        return list(candidates)
    return [c for c in candidates if not _has_errors(c) and _warning_codes(c) <= acknowledged]


def create_batch(
    session: Session,
    *,
    company_symbol: str,
    decision: BatchDecision,
    filters: BatchFilters,
    acknowledge_warnings: frozenset[str],
    actor: str,
    settings: Settings,
) -> ReviewBatch:
    if acknowledge_warnings and decision is not BatchDecision.APPROVE:
        raise DomainValidationError("warnings can only be acknowledged for an approval batch")
    company = get_company_by_symbol(session, company_symbol)
    candidates = find_eligible(session, company.id, decision, filters, acknowledge_warnings)
    if not candidates:
        raise EmptyBatchError(f"no candidates are eligible to {decision.value} with these filters")
    if len(candidates) > settings.review_batch_max_items:
        raise DomainValidationError(
            f"{len(candidates)} candidates match; a batch may hold at most "
            f"{settings.review_batch_max_items}. Narrow the filters."
        )
    prints = [fingerprint(c) for c in candidates]
    batch = ReviewBatch(
        company_id=company.id,
        decision=decision,
        status=BatchStatus.PREVIEWED,
        filters=filters.model_dump(mode="json", exclude_none=True),
        acknowledged_warnings=sorted(acknowledge_warnings),
        item_count=len(candidates),
        fingerprint=hashlib.sha256("\n".join(prints).encode()).hexdigest(),
        created_by=actor,
        expires_at=utc_now() + timedelta(minutes=settings.review_batch_ttl_minutes),
        items=[
            ReviewBatchItem(candidate_id=c.id, position=index, fingerprint=print_)
            for index, (c, print_) in enumerate(zip(candidates, prints, strict=True))
        ],
    )
    session.add(batch)
    session.flush()
    return batch


def get_batch(session: Session, batch_id: uuid.UUID, *, lock: bool = False) -> ReviewBatch:
    statement = select(ReviewBatch).where(ReviewBatch.id == batch_id)
    batch = session.scalar(statement.with_for_update() if lock else statement)
    if batch is None:
        raise NotFoundError("review batch not found", context={"batch_id": str(batch_id)})
    return batch


def batch_candidates(session: Session, batch: ReviewBatch) -> list[CandidateFact]:
    """The batch's candidates in preview order, as they are now."""
    by_id = {
        c.id: c
        for c in session.scalars(
            select(CandidateFact).where(
                CandidateFact.id.in_([item.candidate_id for item in batch.items])
            )
        )
    }
    return [by_id[item.candidate_id] for item in batch.items]


def _require_open(batch: ReviewBatch, actor: str) -> None:
    if batch.status is not BatchStatus.PREVIEWED:
        when = (
            f" by {batch.applied_by} at {batch.applied_at:%Y-%m-%d %H:%M:%S %Z}"
            if (batch.applied_at)
            else ""
        )
        raise BatchClosedError(f"batch was already {batch.status.value}{when}")
    if batch.created_by != actor:
        raise PermissionDeniedError(
            "only the reviewer who previewed a batch can apply or cancel it"
        )


def apply_batch(
    session: Session,
    batch_id: uuid.UUID,
    *,
    actor: str,
    note: str,
    confirm_item_count: int,
) -> ReviewBatch:
    """Apply the batch's decision to every previewed candidate, or to none."""
    note = note.strip()
    if not note:
        raise DomainValidationError("a review note is required")
    batch = get_batch(session, batch_id, lock=True)
    _require_open(batch, actor)
    if utc_now() > batch.expires_at:
        raise StaleBatchError(
            f"the preview expired at {batch.expires_at:%Y-%m-%d %H:%M:%S %Z}; preview again"
        )
    if confirm_item_count != batch.item_count:
        raise DomainValidationError(
            f"confirmation does not match the preview: it has {batch.item_count} items, "
            f"not {confirm_item_count}"
        )

    ids = [item.candidate_id for item in batch.items]
    current = {
        c.id: c
        for c in session.scalars(
            select(CandidateFact)
            .where(CandidateFact.id.in_(ids))
            .order_by(CandidateFact.id)  # consistent lock order
            .with_for_update()
        )
    }
    changed = [
        item.candidate_id
        for item in batch.items
        if item.candidate_id not in current
        or fingerprint(current[item.candidate_id]) != item.fingerprint
    ]
    if changed:
        raise StaleBatchError(
            f"{len(changed)} of {batch.item_count} candidates changed since the preview "
            f"(first: {changed[0]}); nothing was applied. Preview again.",
            context={"changed": [str(c) for c in changed]},
        )

    acknowledged = frozenset(batch.acknowledged_warnings)
    for item in batch.items:
        candidate = current[item.candidate_id]
        try:
            if batch.decision is BatchDecision.APPROVE:
                review.approve_candidate(
                    session,
                    candidate.id,
                    actor=actor,
                    note=note,
                    acknowledge_warnings=_warning_codes(candidate) <= acknowledged,
                    batch_id=batch.id,
                )
            else:
                review.reject_candidate(
                    session, candidate.id, actor=actor, reason=note, batch_id=batch.id
                )
        except FinuraError as exc:
            # The whole transaction rolls back; no candidate of the batch is decided.
            raise StaleBatchError(
                f"candidate {candidate.id} can no longer be {batch.decision.value}d "
                f"({exc.message}); nothing was applied. Preview again.",
                context={"candidate_id": str(candidate.id)},
            ) from exc

    batch.status = BatchStatus.APPLIED
    batch.applied_by = actor
    batch.applied_at = utc_now()
    batch.note = note
    session.flush()
    return batch


def cancel_batch(session: Session, batch_id: uuid.UUID, *, actor: str) -> ReviewBatch:
    batch = get_batch(session, batch_id, lock=True)
    _require_open(batch, actor)
    batch.status = BatchStatus.CANCELLED
    session.flush()
    return batch


def batch_audit(session: Session, batch_id: uuid.UUID) -> list[CandidateReviewEvent]:
    get_batch(session, batch_id)
    return list(
        session.scalars(
            select(CandidateReviewEvent)
            .where(CandidateReviewEvent.batch_id == batch_id)
            .order_by(CandidateReviewEvent.created_at, CandidateReviewEvent.id)
        ).all()
    )
