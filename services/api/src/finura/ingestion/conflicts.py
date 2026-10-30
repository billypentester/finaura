"""Cross-document conflict state of undecided candidates.

One rule, re-applied whenever the evidence changes (new document, approval,
rejection): an undecided candidate conflicts with every other non-rejected
candidate and every non-rejected financial fact that reports a *different*
value for the same identity. Rejecting the wrong value therefore unblocks the
right one automatically.
"""

import uuid
from collections import defaultdict
from collections.abc import Iterable
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from finura.evidence.enums import EvidenceStatus
from finura.evidence.models import SourceDocument
from finura.financials.enums import PeriodType, StatementScope, StatementType
from finura.financials.models import FinancialFact
from finura.ingestion.models import (
    CandidateFact,
    CandidateReviewEvent,
    CandidateStatus,
    ReviewAction,
)
from finura.validation.issues import Issue, error, has_errors

CONFLICT_CODE = "conflicting_values"
UNDECIDED = (CandidateStatus.PENDING_REVIEW, CandidateStatus.BLOCKED)

Identity = tuple[str, StatementType, StatementScope, PeriodType, date | None, date]


def candidate_identity(candidate: CandidateFact) -> Identity | None:
    if (
        candidate.concept is None
        or candidate.statement_type is None
        or candidate.statement_scope is None
        or candidate.period_type is None
        or candidate.period_end is None
        or candidate.normalized_value is None
    ):
        return None
    return (
        candidate.concept,
        candidate.statement_type,
        candidate.statement_scope,
        candidate.period_type,
        candidate.period_start,
        candidate.period_end,
    )


def _fact_identity(fact: FinancialFact) -> Identity:
    return (
        fact.concept,
        fact.statement_type,
        fact.statement_scope,
        fact.period_type,
        fact.period_start,
        fact.period_end,
    )


def apply_status(candidate: CandidateFact, issues: list[Issue]) -> None:
    candidate.issues = [issue.to_json() for issue in issues]
    candidate.status = (
        CandidateStatus.BLOCKED if has_errors(issues) else CandidateStatus.PENDING_REVIEW
    )


def refresh_conflicts(
    session: Session,
    company_id: uuid.UUID,
    identities: Iterable[Identity],
    *,
    actor: str,
    reason: str,
    new_job_id: uuid.UUID | None = None,
) -> None:
    """Recompute conflict issues; candidates of ``new_job_id`` get no audit event.

    Loads every relevant candidate and fact in three queries, then groups by
    identity in memory.
    """
    wanted = set(identities)
    if not wanted:
        return
    concepts = {identity[0] for identity in wanted}
    candidates_by_identity: dict[Identity, list[CandidateFact]] = defaultdict(list)
    for candidate in session.scalars(
        select(CandidateFact)
        .where(
            CandidateFact.company_id == company_id,
            CandidateFact.status.not_in((CandidateStatus.REJECTED, CandidateStatus.SUPERSEDED)),
            CandidateFact.concept.in_(concepts),
        )
        .order_by(CandidateFact.created_at, CandidateFact.id)
        .with_for_update()
    ):
        identity = candidate_identity(candidate)
        if identity in wanted:
            candidates_by_identity[identity].append(candidate)
    facts_by_identity: dict[Identity, list[tuple[FinancialFact, str]]] = defaultdict(list)
    for fact, title in session.execute(
        select(FinancialFact, SourceDocument.title)
        .join(SourceDocument, SourceDocument.id == FinancialFact.source_document_id)
        .where(
            FinancialFact.company_id == company_id,
            FinancialFact.validation_status != EvidenceStatus.REJECTED,
            FinancialFact.concept.in_(concepts),
        )
    ):
        facts_by_identity[_fact_identity(fact)].append((fact, title))
    document_ids = {c.document_id for group in candidates_by_identity.values() for c in group}
    titles: dict[uuid.UUID, str] = dict(
        session.execute(
            select(SourceDocument.id, SourceDocument.title).where(
                SourceDocument.id.in_(document_ids)
            )
        ).all()
    )

    for identity, candidates in candidates_by_identity.items():
        facts = facts_by_identity.get(identity, [])
        for candidate in candidates:
            if candidate.status not in UNDECIDED:
                continue
            kept = [Issue.from_json(i) for i in candidate.issues if i["code"] != CONFLICT_CODE]
            conflicts = [
                error(
                    CONFLICT_CODE,
                    f"'{titles.get(other.document_id, 'another document')}' page "
                    f"{other.page_number} reads {other.normalized_value:,} for the same item "
                    "and period",
                )
                for other in candidates
                # Approved candidates are represented by their facts below.
                if other.status in UNDECIDED
                and other.id != candidate.id
                and other.normalized_value != candidate.normalized_value
            ]
            conflicts += [
                error(
                    CONFLICT_CODE,
                    f"approved fact from '{title}' page {fact.page_number} is "
                    f"{fact.normalized_value:,} for the same item and period",
                )
                for fact, title in facts
                if fact.normalized_value != candidate.normalized_value
            ]
            before_status, before_issues = candidate.status, candidate.issues
            apply_status(candidate, kept + conflicts)
            changed = candidate.status != before_status or candidate.issues != before_issues
            if changed and candidate.job_id != new_job_id:
                session.add(
                    CandidateReviewEvent(
                        candidate_id=candidate.id,
                        action=ReviewAction.REVALIDATED,
                        from_status=before_status,
                        to_status=candidate.status,
                        actor=actor,
                        note=f"conflict check re-run: {reason}",
                    )
                )
    session.flush()
