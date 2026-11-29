"""Dividend history (third-party, from the owner's market database)."""

from dataclasses import asdict

from fastapi import APIRouter

from finura.api.deps import ActorDep, SessionDep, SettingsDep
from finura.api.errors import ErrorResponse
from finura.companies.service import get_company_by_symbol
from finura.db.base import utc_now
from finura.dividends import service
from finura.dividends.schemas import (
    DividendAnalysisRead,
    DividendList,
    DividendRead,
    DividendRefreshRead,
)
from finura.financials.enums import StatementScope
from finura.reports.market_database import company_dividend_events

router = APIRouter(prefix="/companies/{symbol}/dividends", tags=["dividends"])

_ERRORS: dict[int | str, dict[str, object]] = {
    code: {"model": ErrorResponse} for code in (403, 404, 422, 502)
}


@router.get("", response_model=DividendList, responses=_ERRORS)
def list_dividends(session: SessionDep, symbol: str) -> DividendList:
    """Stored dividends, newest first, each with the issues found in it."""
    company = get_company_by_symbol(session, symbol)
    source = service.dividend_source(session)
    return DividendList(
        symbol=company.symbol,
        source=source.code,
        attribution=source.attribution,
        third_party=True,
        items=[
            DividendRead.from_assessed(d)
            for d in service.stored_dividends(session, company.id, source.id)
        ],
    )


@router.get("/analysis", response_model=DividendAnalysisRead, responses=_ERRORS)
def dividend_analysis(
    session: SessionDep, symbol: str, scope: StatementScope
) -> DividendAnalysisRead:
    """Dividends per fiscal year with payout, cover, yield and consistency (third-party).

    ``scope`` chooses the EPS for payout and cover. 422 when the face value is not recorded.
    """
    return DividendAnalysisRead.from_result(
        scope, service.dividend_analysis(session, symbol, scope)
    )


@router.post("/refresh", response_model=DividendRefreshRead, responses=_ERRORS)
def refresh_dividends(
    session: SessionDep, settings: SettingsDep, actor: ActorDep, symbol: str
) -> DividendRefreshRead:
    """Read the company's dividends from the market database and store new ones."""
    company = get_company_by_symbol(session, symbol)
    service.dividend_source(session)  # refuse before connecting when the source may not be used
    retrieved_at = utc_now()
    result = service.refresh_dividends(
        session,
        company.symbol,
        company_dividend_events(settings, company.symbol),
        retrieved_at=retrieved_at,
        actor=actor,
    )
    return DividendRefreshRead.model_validate(
        {**asdict(result), "revisions": [asdict(r) for r in result.revisions]}
    )
