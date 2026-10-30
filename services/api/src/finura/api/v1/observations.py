"""Third-party figures for a company, kept apart from facts."""

from dataclasses import asdict
from typing import Annotated

from fastapi import APIRouter, Query

from finura.api.auth import IngestorDep, PrincipalDep, SettingsDep
from finura.api.deps import SessionDep
from finura.api.errors import ErrorResponse
from finura.companies.service import get_company_by_symbol
from finura.observations import service
from finura.observations.schemas import ObservationList, ObservationRead, ObservationRefreshRead

router = APIRouter(prefix="/companies/{symbol}/observations", tags=["observations"])

_ERRORS: dict[int | str, dict[str, object]] = {
    code: {"model": ErrorResponse} for code in (401, 403, 404, 422, 502)
}
SourceCode = Annotated[str, Query(pattern=r"^[a-z][a-z0-9_]*$", max_length=64)]


@router.get("", response_model=ObservationList, responses=_ERRORS)
def list_observations(
    session: SessionDep,
    _: PrincipalDep,
    symbol: str,
    source: SourceCode | None = None,
    concept: Annotated[str | None, Query(max_length=128)] = None,
    limit: Annotated[int, Query(ge=1, le=2000)] = 500,
) -> ObservationList:
    """Stored third-party observations, newest period first."""
    company = get_company_by_symbol(session, symbol)
    rows = service.stored_observations(
        session, company.id, source_code=source, concept=concept, limit=limit
    )
    return ObservationList(
        symbol=company.symbol,
        items=[
            ObservationRead.model_validate({**_columns(observation), "source": source.code})
            for observation, source in rows
        ],
    )


def _columns(observation: object) -> dict[str, object]:
    return {
        name: getattr(observation, name)
        for name in ObservationRead.model_fields
        if name != "source"
    }


@router.post("/refresh", response_model=ObservationRefreshRead, responses=_ERRORS)
def refresh_observations(
    session: SessionDep,
    settings: SettingsDep,
    principal: IngestorDep,
    symbol: str,
    source: SourceCode,
) -> ObservationRefreshRead:
    """Fetch the company's figures from a third-party source and store them."""
    summary = service.refresh_observations(
        session, symbol, source, settings=settings, actor=principal.actor
    )
    return ObservationRefreshRead.model_validate(asdict(summary))
