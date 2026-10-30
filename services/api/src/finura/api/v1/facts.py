from datetime import date
from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import func, select

from finura.api.auth import PrincipalDep
from finura.api.deps import SessionDep
from finura.api.errors import ErrorResponse
from finura.companies.service import get_company_by_symbol
from finura.evidence.enums import EvidenceStatus
from finura.financials.enums import PeriodType, StatementScope
from finura.financials.models import FinancialFact
from finura.financials.schemas import FinancialFactRead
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
    responses={code: {"model": ErrorResponse} for code in (401, 404)},
)
def list_verified_facts(
    session: SessionDep,
    _: PrincipalDep,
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
    checks = observations.checks_by_item(session, list(facts), company.id)
    reads = []
    for fact in facts:
        read = FinancialFactRead.model_validate(fact)
        read.external_checks = [
            ExternalCheckRead.model_validate(c) for c in checks.get(fact.id, [])
        ]
        reads.append(read)
    return FactList(
        items=reads,
        total=total,
        limit=limit,
        offset=offset,
    )
