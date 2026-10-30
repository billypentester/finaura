"""Deterministic metrics calculated from verified facts."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Response, status

from finura.api.auth import PrincipalDep
from finura.api.deps import SessionDep
from finura.api.errors import ErrorResponse
from finura.calculations import service
from finura.calculations.definitions import GROWTH, METRICS
from finura.calculations.schemas import (
    CalculationRunRead,
    CalculationRunSummary,
    CalculationStatusRead,
    MetricCategoryRead,
    MetricDefinitionRead,
    MetricRowRead,
    MetricTableRead,
    MetricValueRead,
)
from finura.financials.enums import StatementScope
from finura.financials.fiscal import Frequency
from finura.financials.schemas import ColumnRead
from finura.financials.statements import DEFAULT_PERIODS

router = APIRouter(tags=["calculations"])

_ERRORS: dict[int | str, dict[str, object]] = {
    code: {"model": ErrorResponse} for code in (401, 404)
}


@router.post(
    "/companies/{symbol}/calculation-runs",
    response_model=CalculationRunRead,
    status_code=status.HTTP_201_CREATED,
    responses={**_ERRORS, 200: {"model": CalculationRunRead}},
)
def run_calculations(
    session: SessionDep,
    principal: PrincipalDep,
    response: Response,
    symbol: str,
    scope: StatementScope,
) -> CalculationRunRead:
    """Calculate every metric from the company's verified facts in one statement scope.

    Returns 201 for a new run, or 200 with the stored run when the verified
    facts have not changed since it was calculated.
    """
    run, created = service.run_calculations(
        session, company_symbol=symbol, scope=scope, actor=principal.actor
    )
    if not created:
        response.status_code = status.HTTP_200_OK
    return CalculationRunRead.model_validate(run)


@router.get(
    "/companies/{symbol}/calculation-runs/latest",
    response_model=CalculationStatusRead,
    responses=_ERRORS,
)
def latest_calculation_run(
    session: SessionDep, _: PrincipalDep, symbol: str, scope: StatementScope
) -> CalculationStatusRead:
    """The latest stored run in a scope, without calculating anything.

    ``latest_is_current`` is false when verified facts changed after that run
    (or no run exists): post to ``calculation-runs`` to recalculate.
    """
    return CalculationStatusRead.model_validate(
        service.calculation_status(session, company_symbol=symbol, scope=scope)
    )


@router.get("/companies/{symbol}/metric-table", response_model=MetricTableRead, responses=_ERRORS)
def get_metric_table(
    session: SessionDep,
    _: PrincipalDep,
    symbol: str,
    scope: StatementScope,
    frequency: Frequency = Frequency.ANNUAL,
    periods: Annotated[int | None, Query(ge=1, le=20)] = None,
) -> MetricTableRead:
    """Every defined metric by fiscal period, from the latest stored run, without calculating."""
    table = service.metric_table(
        session,
        company_symbol=symbol,
        scope=scope,
        frequency=frequency,
        periods=periods or DEFAULT_PERIODS[frequency],
    )
    run = table.status.latest_run
    return MetricTableRead(
        symbol=symbol.upper(),
        statement_scope=scope,
        frequency=frequency,
        fact_count=table.status.fact_count,
        latest_run=CalculationRunSummary.model_validate(run) if run else None,
        latest_is_current=table.status.latest_is_current,
        columns=[ColumnRead.model_validate(c) for c in table.columns],
        categories=[
            MetricCategoryRead(
                category=category.value,
                rows=[
                    MetricRowRead(
                        key=row.key,
                        name=row.name,
                        unit=row.unit,
                        formula=row.formula,
                        cells=[MetricValueRead.model_validate(c) if c else None for c in row.cells],
                        reason=row.reason,
                    )
                    for row in rows
                ],
            )
            for category, rows in table.categories
        ],
    )


@router.get("/calculation-runs/{run_id}", response_model=CalculationRunRead, responses=_ERRORS)
def get_calculation_run(
    session: SessionDep, _: PrincipalDep, run_id: uuid.UUID
) -> CalculationRunRead:
    return CalculationRunRead.model_validate(service.get_run(session, run_id))


@router.get("/metric-definitions", response_model=list[MetricDefinitionRead])
def metric_definitions() -> list[MetricDefinitionRead]:
    """Every formula Finura calculates. Public: definitions contain no company data."""
    return [
        MetricDefinitionRead(
            key=m.key,
            name=m.name,
            category=m.category.value,
            unit=m.unit,
            formula=m.formula,
            basis=m.basis.value,
            note=m.note,
        )
        for m in METRICS
    ] + [
        MetricDefinitionRead(
            key=g.key,
            name=g.name,
            category=g.category.value,
            unit=g.unit,
            formula=g.formula,
            basis=None,
            note=None,
        )
        for g in GROWTH
    ]
