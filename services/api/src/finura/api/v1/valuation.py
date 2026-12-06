"""Valuation multiples, and intrinsic-value models, at the latest final share price."""

from fastapi import APIRouter, Response, status

from finura.api.deps import ActorDep, SessionDep
from finura.api.errors import ErrorResponse
from finura.financials.enums import StatementScope
from finura.valuation import service
from finura.valuation.schemas import (
    ValuationModelDefaultsRead,
    ValuationModelRunCreate,
    ValuationModelRunRead,
    ValuationModelStatusRead,
    ValuationRunRead,
    ValuationStatusRead,
)

router = APIRouter(prefix="/companies/{symbol}/valuation-runs", tags=["valuation"])

_ERRORS: dict[int | str, dict[str, object]] = {
    code: {"model": ErrorResponse} for code in (404, 422)
}


@router.post(
    "",
    response_model=ValuationRunRead,
    status_code=status.HTTP_201_CREATED,
    responses={**_ERRORS, 200: {"model": ValuationRunRead}},
)
def run_valuation(
    session: SessionDep, actor: ActorDep, response: Response, symbol: str, scope: StatementScope
) -> ValuationRunRead:
    """Value the company at its latest final price in one statement scope.

    Returns 201 for a new run, or 200 with the stored run when the price and
    inputs have not changed. 422 when no final price is stored.
    """
    run, created = service.run_valuation(session, company_symbol=symbol, scope=scope, actor=actor)
    if not created:
        response.status_code = status.HTTP_200_OK
    return ValuationRunRead.model_validate(run)


@router.get("/latest", response_model=ValuationStatusRead, responses=_ERRORS)
def latest_valuation_run(
    session: SessionDep, symbol: str, scope: StatementScope
) -> ValuationStatusRead:
    """The latest stored run in a scope, and whether its inputs are still current."""
    return ValuationStatusRead.model_validate(
        service.valuation_status(session, company_symbol=symbol, scope=scope)
    )


models_router = APIRouter(prefix="/companies/{symbol}/valuation-model-runs", tags=["valuation"])


@models_router.post(
    "",
    response_model=ValuationModelRunRead,
    status_code=status.HTTP_201_CREATED,
    responses={**_ERRORS, 200: {"model": ValuationModelRunRead}},
)
def run_valuation_models(
    session: SessionDep,
    actor: ActorDep,
    response: Response,
    symbol: str,
    scope: StatementScope,
    body: ValuationModelRunCreate,
) -> ValuationModelRunRead:
    """Discounted cash flow and dividend discount values with the owner's assumptions.

    Rates are decimal fractions sent as strings ("0.18"), never floats.
    Returns 201 for a new run, or 200 with the stored run when the price,
    inputs and assumptions have not changed. 422 when no final price is stored
    or the assumptions are invalid.
    """
    run, created = service.run_valuation_models(
        session, company_symbol=symbol, scope=scope, request=body, actor=actor
    )
    if not created:
        response.status_code = status.HTTP_200_OK
    return ValuationModelRunRead.model_validate(run)


@models_router.get("/defaults", response_model=ValuationModelDefaultsRead, responses=_ERRORS)
def valuation_model_defaults(
    session: SessionDep, symbol: str, scope: StatementScope
) -> ValuationModelDefaultsRead:
    """The market-based default assumptions for the company, ready to run or adjust.

    Cost of equity from the 10-year PIB yield plus an equity risk premium, set
    growth rates, and the company's own average payout, with the defaults
    version and the dividends and EPS the payout comes from. 422 when no payout
    can be worked out.
    """
    return service.market_default_assumptions(session, company_symbol=symbol, scope=scope)


@models_router.get("/latest", response_model=ValuationModelStatusRead, responses=_ERRORS)
def latest_valuation_model_run(
    session: SessionDep, symbol: str, scope: StatementScope
) -> ValuationModelStatusRead:
    """The latest stored model run in a scope, whether it is still current, and if not why
    (per model: a change to the dividend discount's payout leaves the discounted cash flow
    current)."""
    return ValuationModelStatusRead.model_validate(
        service.valuation_model_status(session, company_symbol=symbol, scope=scope)
    )
