import uuid
from collections.abc import Sequence
from typing import Annotated

from fastapi import APIRouter, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from finura.api.deps import ActorDep, SessionDep
from finura.api.errors import ErrorResponse
from finura.ingestion import auto_approval, review, service
from finura.ingestion.models import CandidateFact, CandidateStatus, IngestionJob
from finura.ingestion.schemas import (
    ApproveRequest,
    AutoApprovalRead,
    CandidateCounts,
    CandidateList,
    CandidateRead,
    JobRead,
    ReconciliationRead,
    RejectRequest,
)
from finura.observations import service as observations
from finura.observations.schemas import ExternalCheckRead
from finura.observations.service import ExternalCheck

router = APIRouter(tags=["ingestion"])

_ERRORS: dict[int | str, dict[str, object]] = {
    code: {"model": ErrorResponse} for code in (404, 409)
}


def job_read(
    session: Session, job: IngestionJob, counts: dict[CandidateStatus, int] | None = None
) -> JobRead:
    if counts is None:
        counts = service.candidate_counts(session, job.id)
    return JobRead.model_validate(
        {
            **{
                column: getattr(job, column)
                for column in JobRead.model_fields
                if hasattr(job, column)
            },
            "candidates": CandidateCounts(**{status.value: n for status, n in counts.items()}),
            "reconciliations": [ReconciliationRead.model_validate(r) for r in job.reconciliations],
        }
    )


@router.get("/ingestion-jobs/{job_id}", response_model=JobRead, responses=_ERRORS)
def get_job(session: SessionDep, job_id: uuid.UUID) -> JobRead:
    return job_read(session, service.get_job(session, job_id))


@router.get("/ingestion-jobs/{job_id}/candidates", response_model=CandidateList, responses=_ERRORS)
def list_candidates(
    session: SessionDep,
    job_id: uuid.UUID,
    status: CandidateStatus | None = None,
    concept: Annotated[str | None, Query(max_length=128)] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> CandidateList:
    service.get_job(session, job_id)
    statement = select(CandidateFact).where(CandidateFact.job_id == job_id)
    if status is not None:
        statement = statement.where(CandidateFact.status == status)
    if concept is not None:
        statement = statement.where(CandidateFact.concept == concept)
    total = session.scalar(select(func.count()).select_from(statement.subquery())) or 0
    rows = session.scalars(
        statement.order_by(CandidateFact.page_number, CandidateFact.created_at, CandidateFact.id)
        .limit(limit)
        .offset(offset)
    ).all()
    checks = observations.checks_by_item(session, list(rows), rows[0].company_id if rows else None)
    assessments = _assessments(session, rows)
    return CandidateList(
        items=[candidate_read(r, checks.get(r.id, []), assessments.get(r.id)) for r in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/candidate-facts/{candidate_id}", response_model=CandidateRead, responses=_ERRORS)
def get_candidate(session: SessionDep, candidate_id: uuid.UUID) -> CandidateRead:
    candidate = review.get_candidate(session, candidate_id)
    checks = observations.checks_by_item(session, [candidate], candidate.company_id)
    return candidate_read(
        candidate,
        checks.get(candidate.id, []),
        _assessments(session, [candidate]).get(candidate.id),
    )


def _assessments(
    session: Session, candidates: Sequence[CandidateFact]
) -> dict[uuid.UUID, AutoApprovalRead]:
    """The corroboration policy's view of the pending candidates among these (one company)."""
    pending = [c for c in candidates if c.status is CandidateStatus.PENDING_REVIEW]
    if not pending:
        return {}
    return {
        evaluation.candidate.id: AutoApprovalRead.from_evaluation(evaluation)
        for evaluation in auto_approval.evaluate(session, pending[0].company_id, pending)
    }


def candidate_read(
    candidate: CandidateFact,
    checks: list[ExternalCheck],
    assessment: AutoApprovalRead | None = None,
) -> CandidateRead:
    read = CandidateRead.model_validate(candidate)
    read.external_checks = [ExternalCheckRead.model_validate(c) for c in checks]
    read.auto_approval = assessment
    return read


@router.post(
    "/candidate-facts/{candidate_id}/approve", response_model=CandidateRead, responses=_ERRORS
)
def approve_candidate(
    session: SessionDep,
    actor: ActorDep,
    candidate_id: uuid.UUID,
    body: ApproveRequest,
) -> CandidateRead:
    """Persist the candidate as a verified financial fact. Blocked candidates are refused."""
    candidate = review.approve_candidate(
        session,
        candidate_id,
        actor=actor,
        note=body.note,
        acknowledge_warnings=body.acknowledge_warnings,
    )
    return CandidateRead.model_validate(candidate)


@router.post(
    "/candidate-facts/{candidate_id}/reject", response_model=CandidateRead, responses=_ERRORS
)
def reject_candidate(
    session: SessionDep,
    actor: ActorDep,
    candidate_id: uuid.UUID,
    body: RejectRequest,
) -> CandidateRead:
    candidate = review.reject_candidate(session, candidate_id, actor=actor, reason=body.reason)
    return CandidateRead.model_validate(candidate)
