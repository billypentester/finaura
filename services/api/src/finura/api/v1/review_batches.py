"""Batch review: preview a filtered set of candidates, then confirm one decision for all."""

import uuid

from fastapi import APIRouter, status
from sqlalchemy.orm import Session

from finura.api.auth import ReviewerDep, SettingsDep
from finura.api.deps import SessionDep
from finura.api.errors import ErrorResponse
from finura.ingestion import batch_review
from finura.ingestion.models import ReviewBatch
from finura.ingestion.schemas import (
    BatchApply,
    BatchAuditEntry,
    BatchCreate,
    BatchItemRead,
    BatchRead,
)

router = APIRouter(prefix="/review-batches", tags=["review"])

_ERRORS: dict[int | str, dict[str, object]] = {
    code: {"model": ErrorResponse} for code in (401, 403, 404, 409)
}


def batch_read(session: Session, batch: ReviewBatch) -> BatchRead:
    candidates = batch_review.batch_candidates(session, batch)
    return BatchRead(
        id=batch.id,
        company_id=batch.company_id,
        decision=batch.decision,
        status=batch.status,
        filters=batch.filters,
        acknowledged_warnings=batch.acknowledged_warnings,
        item_count=batch.item_count,
        fingerprint=batch.fingerprint,
        created_by=batch.created_by,
        created_at=batch.created_at,
        expires_at=batch.expires_at,
        applied_by=batch.applied_by,
        applied_at=batch.applied_at,
        note=batch.note,
        items=[
            BatchItemRead(
                position=item.position,
                candidate_id=c.id,
                status=c.status,
                document_id=c.document_id,
                page_number=c.page_number,
                original_label=c.original_label,
                original_value=c.original_value,
                concept=c.concept,
                normalized_value=c.normalized_value,
                currency=c.currency,
                statement_type=c.statement_type,
                statement_scope=c.statement_scope,
                period_type=c.period_type,
                period_start=c.period_start,
                period_end=c.period_end,
                issue_codes=sorted({i["code"] for i in c.issues}),
            )
            for item, c in zip(batch.items, candidates, strict=True)
        ],
    )


@router.post("", response_model=BatchRead, status_code=status.HTTP_201_CREATED, responses=_ERRORS)
def preview_batch(
    session: SessionDep, settings: SettingsDep, principal: ReviewerDep, body: BatchCreate
) -> BatchRead:
    """Preview: fix the exact eligible candidates. Nothing is decided yet."""
    batch = batch_review.create_batch(
        session,
        company_symbol=body.company_symbol,
        decision=body.decision,
        filters=body.filters,
        acknowledge_warnings=frozenset(body.acknowledge_warnings),
        actor=principal.actor,
        settings=settings,
    )
    return batch_read(session, batch)


@router.get("/{batch_id}", response_model=BatchRead, responses=_ERRORS)
def get_batch(session: SessionDep, _: ReviewerDep, batch_id: uuid.UUID) -> BatchRead:
    return batch_read(session, batch_review.get_batch(session, batch_id))


@router.post("/{batch_id}/apply", response_model=BatchRead, responses=_ERRORS)
def apply_batch(
    session: SessionDep, principal: ReviewerDep, batch_id: uuid.UUID, body: BatchApply
) -> BatchRead:
    """Confirm: apply the decision to every previewed candidate, or to none."""
    batch = batch_review.apply_batch(
        session,
        batch_id,
        actor=principal.actor,
        note=body.note,
        confirm_item_count=body.confirm_item_count,
    )
    return batch_read(session, batch)


@router.post("/{batch_id}/cancel", response_model=BatchRead, responses=_ERRORS)
def cancel_batch(session: SessionDep, principal: ReviewerDep, batch_id: uuid.UUID) -> BatchRead:
    return batch_read(session, batch_review.cancel_batch(session, batch_id, actor=principal.actor))


@router.get("/{batch_id}/audit", response_model=list[BatchAuditEntry], responses=_ERRORS)
def batch_audit(session: SessionDep, _: ReviewerDep, batch_id: uuid.UUID) -> list[BatchAuditEntry]:
    """One audit event per decided candidate, with the evidence it was decided on."""
    return [
        BatchAuditEntry.model_validate(event)
        for event in batch_review.batch_audit(session, batch_id)
    ]
