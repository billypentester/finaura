"""Company lookup and free-text resolution."""

import re

from sqlalchemy import Select, func, or_, select
from sqlalchemy.orm import Session

from finura.companies.models import Company, CompanyAlias
from finura.companies.schemas import (
    CompanyPage,
    CompanyRead,
    CompanyResolution,
    MatchType,
    ResolutionStatus,
)
from finura.core.errors import NotFoundError

MAX_CANDIDATES = 10
_WHITESPACE = re.compile(r"\s+")


def normalize_alias(text: str) -> str:
    return _WHITESPACE.sub(" ", text).strip().lower()


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def get_company_by_symbol(session: Session, symbol: str) -> Company:
    company = session.scalar(select(Company).where(Company.symbol == symbol.strip().upper()))
    if company is None:
        raise NotFoundError("company not found", context={"symbol": symbol})
    return company


def search_companies(
    session: Session, query: str | None, *, limit: int, offset: int
) -> CompanyPage:
    statement = select(Company)
    if query and query.strip():
        pattern = f"%{_escape_like(normalize_alias(query))}%"
        alias_match = select(CompanyAlias.company_id).where(
            CompanyAlias.alias.like(pattern, escape="\\")
        )
        statement = statement.where(
            or_(
                func.lower(Company.symbol).like(pattern, escape="\\"),
                func.lower(Company.name).like(pattern, escape="\\"),
                Company.id.in_(alias_match),
            )
        )
    total = session.scalar(select(func.count()).select_from(statement.subquery())) or 0
    companies = session.scalars(
        statement.order_by(Company.symbol).limit(limit).offset(offset)
    ).all()
    return CompanyPage(
        items=[CompanyRead.model_validate(company) for company in companies],
        total=total,
        limit=limit,
        offset=offset,
    )


def resolve_company(session: Session, query: str) -> CompanyResolution:
    normalized = normalize_alias(query)
    if not normalized:
        return _unresolved(query, [])

    # Checked in order of precedence; stops at the first exact match.
    exact_checks: list[tuple[MatchType, Select[Company]]] = [
        (MatchType.SYMBOL, select(Company).where(Company.symbol == normalized.upper())),
        (
            MatchType.ALIAS,
            select(Company).join(CompanyAlias).where(CompanyAlias.alias == normalized),
        ),
        (MatchType.NAME, select(Company).where(func.lower(Company.name) == normalized)),
    ]
    for match_type, statement in exact_checks:
        company = session.scalar(statement)
        if company is not None:
            return CompanyResolution(
                query=query,
                status=ResolutionStatus.RESOLVED,
                match_type=match_type,
                company=CompanyRead.model_validate(company),
                candidates=[],
            )

    page = search_companies(session, normalized, limit=MAX_CANDIDATES, offset=0)
    return _unresolved(query, page.items)


def _unresolved(query: str, candidates: list[CompanyRead]) -> CompanyResolution:
    return CompanyResolution(
        query=query,
        status=ResolutionStatus.CANDIDATES if candidates else ResolutionStatus.NOT_FOUND,
        match_type=None,
        company=None,
        candidates=candidates,
    )
