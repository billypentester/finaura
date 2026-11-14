import uuid
from collections import defaultdict
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from finura.api.deps import SessionDep
from finura.api.errors import ErrorResponse
from finura.companies.service import get_company_by_symbol
from finura.evidence.enums import EvidenceStatus
from finura.financials import statements
from finura.financials.enums import PeriodType, StatementScope
from finura.financials.fiscal import Frequency
from finura.financials.models import FactVerificationEvent, FinancialFact
from finura.financials.schemas import (
    ColumnRead,
    FactVerificationEventRead,
    FinancialFactRead,
    StatementCellRead,
    StatementLineRead,
    StatementRead,
    StatementSectionRead,
    ThirdPartyValueRead,
)
from finura.observations import service as observations
from finura.observations.schemas import ExternalCheckRead

router = APIRouter(tags=["facts"])


class FactList(BaseModel):
    items: list[FinancialFactRead]
    total: int
    limit: int
    offset: int


@router.get(
    "/companies/{symbol}/facts",
    response_model=FactList,
    responses={code: {"model": ErrorResponse} for code in (404,)},
)
def list_verified_facts(
    session: SessionDep,
    symbol: str,
    concept: Annotated[str | None, Query(max_length=128)] = None,
    statement_scope: StatementScope | None = None,
    period_type: PeriodType | None = None,
    period_end: date | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> FactList:
    """Financial facts approved on review (status ``verified``), with provenance."""
    company = get_company_by_symbol(session, symbol)
    statement = select(FinancialFact).where(
        FinancialFact.company_id == company.id,
        FinancialFact.validation_status == EvidenceStatus.VERIFIED,
    )
    if concept is not None:
        statement = statement.where(FinancialFact.concept == concept)
    if statement_scope is not None:
        statement = statement.where(FinancialFact.statement_scope == statement_scope)
    if period_type is not None:
        statement = statement.where(FinancialFact.period_type == period_type)
    if period_end is not None:
        statement = statement.where(FinancialFact.period_end == period_end)
    total = session.scalar(select(func.count()).select_from(statement.subquery())) or 0
    facts = session.scalars(
        statement.order_by(FinancialFact.period_end.desc(), FinancialFact.concept)
        .limit(limit)
        .offset(offset)
    ).all()
    return FactList(
        items=list(_with_checks(session, list(facts), company.id).values()),
        total=total,
        limit=limit,
        offset=offset,
    )


def _with_checks(
    session: Session, facts: list[FinancialFact], company_id: uuid.UUID
) -> dict[uuid.UUID, FinancialFactRead]:
    """Facts with what third-party sources report for each and their verification
    history, by fact id."""
    checks = observations.checks_by_item(session, list(facts), company_id)
    history: dict[uuid.UUID, list[FactVerificationEventRead]] = defaultdict(list)
    if facts:
        for event in session.scalars(
            select(FactVerificationEvent)
            .where(FactVerificationEvent.fact_id.in_([fact.id for fact in facts]))
            .order_by(FactVerificationEvent.created_at, FactVerificationEvent.id)
        ):
            history[event.fact_id].append(FactVerificationEventRead.model_validate(event))
    reads: dict[uuid.UUID, FinancialFactRead] = {}
    for fact in facts:
        read = FinancialFactRead.model_validate(fact)
        read.external_checks = [
            ExternalCheckRead.model_validate(c) for c in checks.get(fact.id, [])
        ]
        read.verification_history = history.get(fact.id, [])
        reads[fact.id] = read
    return reads


@router.get(
    "/companies/{symbol}/statements/{statement}",
    response_model=StatementRead,
    responses={code: {"model": ErrorResponse} for code in (404,)},
)
def get_statement(
    session: SessionDep,
    symbol: str,
    statement: statements.StatementKind,
    scope: StatementScope,
    frequency: Frequency = Frequency.ANNUAL,
    periods: Annotated[int | None, Query(ge=1, le=20)] = None,
) -> StatementRead:
    """A statement in Finura's standard template, latest period first.

    Each cell is the verified fact for the line and period or, where there is
    none, a third-party figure marked as such. Empty cells are null.
    """
    company = get_company_by_symbol(session, symbol)
    table = statements.build_statement(
        session,
        company,
        statement,
        scope=scope,
        frequency=frequency,
        periods=periods or statements.DEFAULT_PERIODS[frequency],
    )
    facts = _with_checks(session, table.facts, company.id)

    def cell(found: statements.Cell | None) -> StatementCellRead | None:
        if found is None:
            return None
        third_party = found.third_party
        return StatementCellRead(
            value=found.value,
            unit=found.unit,
            fact=facts[found.fact.id] if found.fact else None,
            third_party=ThirdPartyValueRead.from_row(
                third_party.observation,
                third_party.source.code,
                scope_confirmed=third_party.scope_confirmed,
            )
            if third_party
            else None,
        )

    return StatementRead(
        symbol=company.symbol,
        statement=statement,
        title=table.template.title,
        statement_scope=scope,
        frequency=frequency,
        currency=company.reporting_currency,
        columns=[ColumnRead.model_validate(c) for c in table.columns],
        sections=[
            StatementSectionRead(
                title=section.title,
                lines=[
                    StatementLineRead(
                        key=line.line.key,
                        label=line.line.label,
                        concepts=list(line.line.concepts),
                        emphasis=line.line.emphasis,
                        cells=[cell(c) for c in line.cells],
                    )
                    for line in section.lines
                ],
            )
            for section in table.sections
        ],
    )
