from typing import Annotated

from fastapi import APIRouter, Path, Query

from finura.api.deps import SessionDep
from finura.api.errors import ErrorResponse
from finura.companies import service
from finura.companies.schemas import CompanyPage, CompanyRead, CompanyResolution

router = APIRouter(prefix="/companies", tags=["companies"])


@router.get("", response_model=CompanyPage)
def list_companies(
    session: SessionDep,
    q: Annotated[str | None, Query(max_length=100, description="Symbol or name fragment")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> CompanyPage:
    return service.search_companies(session, q, limit=limit, offset=offset)


@router.get("/resolve", response_model=CompanyResolution)
def resolve_company(
    session: SessionDep,
    query: Annotated[str, Query(min_length=1, max_length=100)],
) -> CompanyResolution:
    """Resolve a symbol or exact company name. Partial matches come back as candidates."""
    return service.resolve_company(session, query)


@router.get("/{symbol}", response_model=CompanyRead, responses={404: {"model": ErrorResponse}})
def get_company(
    session: SessionDep,
    symbol: Annotated[str, Path(min_length=1, max_length=16, pattern=r"^[A-Za-z0-9.\-]+$")],
) -> CompanyRead:
    return CompanyRead.model_validate(service.get_company_by_symbol(session, symbol))
