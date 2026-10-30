"""Recording financial facts and changing their validation status.

Every fact starts as ``provisional``; only validation (Phase 2) may promote it.
Each status change is written to the verification history in the same
transaction as the change itself.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from finura.core.errors import (
    ConflictError,
    DomainValidationError,
    InvalidStateTransitionError,
    NotFoundError,
)
from finura.db.base import violated_constraint
from finura.evidence.enums import EvidenceStatus, can_transition
from finura.financials.models import (
    FACT_IDENTITY_CONSTRAINT,
    FactVerificationEvent,
    FinancialFact,
)
from finura.financials.schemas import FinancialFactCreate


def record_fact(session: Session, payload: FinancialFactCreate, *, actor: str) -> FinancialFact:
    fact = FinancialFact(
        **payload.model_dump(exclude={"transformation"}),
        transformation=[step.model_dump() for step in payload.transformation],
        validation_status=EvidenceStatus.PROVISIONAL,
    )
    fact.verification_events.append(
        FactVerificationEvent(
            from_status=None,
            to_status=EvidenceStatus.PROVISIONAL,
            reason="recorded from source document",
            actor=actor,
        )
    )
    try:
        # Add inside a savepoint so a duplicate is discarded on rollback instead of
        # staying pending and poisoning the caller's transaction.
        with session.begin_nested():
            session.add(fact)
            session.flush()
    except IntegrityError as exc:
        context = {"concept": payload.concept, "document_id": str(payload.source_document_id)}
        constraint = violated_constraint(exc)
        if constraint == FACT_IDENTITY_CONSTRAINT:
            raise ConflictError(
                "a fact with the same concept, period, scope and source document already exists",
                context=context,
            ) from exc
        raise DomainValidationError(
            "the fact references a missing record or violates a data constraint",
            context={**context, "constraint": constraint},
        ) from exc
    return fact


def change_fact_status(
    session: Session,
    fact_id: uuid.UUID,
    target: EvidenceStatus,
    *,
    reason: str,
    actor: str,
) -> FinancialFact:
    if not reason.strip():
        raise DomainValidationError("a reason is required to change a fact's status")
    fact = session.scalar(
        select(FinancialFact).where(FinancialFact.id == fact_id).with_for_update()
    )
    if fact is None:
        raise NotFoundError("financial fact not found", context={"fact_id": str(fact_id)})
    current = fact.validation_status
    if not can_transition(current, target):
        raise InvalidStateTransitionError(
            f"cannot change fact status from {current.value} to {target.value}",
            context={"fact_id": str(fact_id)},
        )
    fact.validation_status = target
    fact.verification_events.append(
        FactVerificationEvent(from_status=current, to_status=target, reason=reason, actor=actor)
    )
    session.flush()
    return fact
