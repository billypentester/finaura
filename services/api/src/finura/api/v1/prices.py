"""Daily market prices (third-party source, stored with provenance)."""

from dataclasses import asdict
from typing import Annotated

from fastapi import APIRouter, Query

from finura.api.auth import IngestorDep, PrincipalDep, SettingsDep
from finura.api.deps import SessionDep
from finura.api.errors import ErrorResponse
from finura.companies.service import get_company_by_symbol
from finura.market import service
from finura.market.schemas import PriceList, PriceRead, RefreshRead
from finura.sources import sarmaaya

router = APIRouter(prefix="/companies/{symbol}/prices", tags=["prices"])

_ERRORS: dict[int | str, dict[str, object]] = {
    code: {"model": ErrorResponse} for code in (401, 403, 404, 502)
}


@router.get("", response_model=PriceList, responses=_ERRORS)
def list_prices(
    session: SessionDep,
    _: PrincipalDep,
    symbol: str,
    limit: Annotated[int, Query(ge=1, le=3650)] = 30,
) -> PriceList:
    """Stored prices, newest first. Rows with ``is_final=false`` may be intraday."""
    company = get_company_by_symbol(session, symbol)
    source = service.price_source(session)
    return PriceList(
        symbol=company.symbol,
        source=source.code,
        attribution=source.attribution,
        items=[
            PriceRead.model_validate(p) for p in service.stored_prices(session, company.id, limit)
        ],
    )


@router.post("/refresh", response_model=RefreshRead, responses=_ERRORS)
def refresh_prices(
    session: SessionDep,
    settings: SettingsDep,
    principal: IngestorDep,
    symbol: str,
    days: Annotated[int, Query(ge=1, le=sarmaaya.MAX_DAYS)] = 30,
) -> RefreshRead:
    """Fetch prices from the source and store them (final days are never overwritten)."""
    result = service.refresh_prices(session, symbol, days, settings=settings, actor=principal.actor)
    return RefreshRead.model_validate(
        {**asdict(result), "revisions": [asdict(r) for r in result.revisions]}
    )
