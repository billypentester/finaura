"""The company brief: a company's record in one fixed, machine-readable shape."""

from fastapi import APIRouter

from finura.api.deps import SessionDep
from finura.api.errors import ErrorResponse
from finura.briefs import service
from finura.briefs.schemas import CompanyBriefRead
from finura.financials.enums import StatementScope

router = APIRouter(prefix="/companies/{symbol}/brief", tags=["briefs"])


@router.get("", response_model=CompanyBriefRead, responses={404: {"model": ErrorResponse}})
def get_brief(
    session: SessionDep, symbol: str, scope: StatementScope | None = None
) -> CompanyBriefRead:
    """Statements, latest metrics, valuation, dividends, price and caveats in one read.

    Read only: runs that are out of date are reported as caveats, not refreshed.
    Without ``scope``, the scope with more verified facts is used.
    """
    return service.company_brief(session, company_symbol=symbol, scope=scope)
