"""Running calculations on a company's verified facts and storing the results."""

import uuid
from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from finura.calculations.definitions import (
    CALCULATION_VERSION,
    GROWTH,
    METRICS,
    Category,
    GrowthDefinition,
    MetricDefinition,
    MetricUnit,
)
from finura.calculations.engine import (
    FactInput,
    FactSet,
    InputUsed,
    MetricResult,
    MetricStatus,
    ThirdPartyInput,
    calculate,
    input_fingerprint,
)
from finura.calculations.models import CalculationRun, MetricValue
from finura.companies.service import get_company_by_symbol
from finura.core.errors import NotFoundError
from finura.evidence.enums import EvidenceStatus
from finura.financials.enums import PeriodType, StatementScope
from finura.financials.fiscal import Column, Frequency, column, in_frequency
from finura.financials.models import FinancialFact
from finura.observations import service as observations


def calculation_inputs(session: Session, company_id: uuid.UUID, scope: StatementScope) -> FactSet:
    """Verified facts, and the third-party figures that may stand in for missing ones.

    Only ``verified`` facts count: provisional, conflicted, stale or rejected
    facts never do. Third-party figures are those the statement tables show
    for the scope (``observations.fallback_values``), limited to sources whose
    scope for the company is stated or evident.
    """
    facts = session.scalars(
        select(FinancialFact).where(
            FinancialFact.company_id == company_id,
            FinancialFact.statement_scope == scope,
            FinancialFact.validation_status == EvidenceStatus.VERIFIED,
        )
    )
    verified = [
        FactInput(
            fact_id=f.id,
            concept=f.concept,
            value=f.normalized_value,
            currency=f.currency,
            period_type=f.period_type,
            period_start=f.period_start,
            period_end=f.period_end,
            document_id=f.source_document_id,
            page_number=f.page_number,
        )
        for f in facts
    ]
    third_party = [
        ThirdPartyInput(
            observation_id=value.observation.id,
            source=value.source.code,
            concept=concept,
            value=value.observation.value,
            precision=value.observation.precision,
            currency=value.observation.currency,
            period_type=period_type,
            period_start=period_start,
            period_end=period_end,
        )
        for (concept, period_type, period_start, period_end), values in (
            observations.fallback_values(session, company_id, scope).items()
        )
        for value in values
        if value.scope_confirmed
    ]
    return FactSet(verified, third_party)


def input_json(used: InputUsed) -> dict[str, Any]:
    period_type, start, end = used.period
    return {
        "concept": used.concept,
        "value": str(used.value),
        "period_type": period_type.value,
        "period_start": start.isoformat() if start else None,
        "period_end": end.isoformat(),
        "fact_ids": [str(i) for i in used.fact_ids],
        "document_ids": [str(i) for i in used.document_ids],
        "pages": list(used.pages),
        "derived_from": used.derived_from,
        "observation_ids": [str(i) for i in used.observation_ids],
        "third_party_sources": list(used.third_party_sources),
    }


def _row(position: int, result: MetricResult) -> MetricValue:
    period_type, start, end = result.period if result.period else (None, None, None)
    return MetricValue(
        position=position,
        metric_key=result.key,
        name=result.name,
        category=result.category,
        unit=result.unit,
        formula=result.formula,
        status=result.status,
        period_type=period_type,
        period_start=start,
        period_end=end,
        value=result.value,
        currency=result.currency,
        reason_code=result.reason_code,
        reason=result.reason,
        provisional=result.provisional,
        inputs=[input_json(i) for i in result.inputs],
    )


def run_calculations(
    session: Session, *, company_symbol: str, scope: StatementScope, actor: str
) -> tuple[CalculationRun, bool]:
    """Calculate every metric; returns the run and whether it was newly created."""
    company = get_company_by_symbol(session, company_symbol)
    facts = calculation_inputs(session, company.id, scope)
    fingerprint = input_fingerprint(facts)
    same_inputs = select(CalculationRun).where(
        CalculationRun.company_id == company.id,
        CalculationRun.statement_scope == scope,
        CalculationRun.calculation_version == CALCULATION_VERSION,
        CalculationRun.input_fingerprint == fingerprint,
    )
    existing = session.scalar(same_inputs)
    if existing is not None:
        return existing, False

    results = calculate(
        facts,
        sector_code=company.sector_code,
        fiscal_year_end_month=company.fiscal_year_end_month,
    )
    run = CalculationRun(
        company_id=company.id,
        statement_scope=scope,
        calculation_version=CALCULATION_VERSION,
        input_fingerprint=fingerprint,
        fact_count=len(facts.facts),
        computed_count=sum(r.status is MetricStatus.COMPUTED for r in results),
        blocked_count=sum(r.status is MetricStatus.BLOCKED for r in results),
        provisional_count=sum(r.provisional for r in results),
        created_by=actor,
        values=[_row(position, r) for position, r in enumerate(results)],
    )
    try:
        with session.begin_nested():
            session.add(run)
            session.flush()
    except IntegrityError:
        # A concurrent request stored the same inputs first.
        concurrent = session.scalar(same_inputs)
        if concurrent is None:
            raise
        return concurrent, False
    return run, True


def get_run(session: Session, run_id: uuid.UUID) -> CalculationRun:
    run = session.get(CalculationRun, run_id)
    if run is None:
        raise NotFoundError("calculation run not found", context={"run_id": str(run_id)})
    return run


@dataclass(frozen=True)
class CalculationStatus:
    fact_count: int
    """Verified facts in the scope now."""
    latest_period_end: date | None
    """The latest period end of those facts."""
    latest_run: CalculationRun | None
    latest_is_current: bool
    """The latest run used exactly the current inputs (verified facts and third-party
    figures) and calculation version."""


def calculation_status(
    session: Session, *, company_symbol: str, scope: StatementScope
) -> CalculationStatus:
    """The most recent stored run, and whether the verified facts have changed since. Read only."""
    company = get_company_by_symbol(session, company_symbol)
    facts = calculation_inputs(session, company.id, scope)
    latest = session.scalar(
        select(CalculationRun)
        .where(CalculationRun.company_id == company.id, CalculationRun.statement_scope == scope)
        .order_by(desc(CalculationRun.created_at))
        .limit(1)
    )
    return CalculationStatus(
        fact_count=len(facts.facts),
        latest_period_end=max((fact.period_end for fact in facts.facts), default=None),
        latest_run=latest,
        latest_is_current=latest is not None
        and latest.calculation_version == CALCULATION_VERSION
        and latest.input_fingerprint == input_fingerprint(facts),
    )


@dataclass(frozen=True)
class MetricRow:
    key: str
    name: str
    unit: MetricUnit
    formula: str
    cells: list[MetricValue | None]
    """One per column."""
    reason: str | None
    """Why the metric has no value in any period, when the run says so."""


@dataclass(frozen=True)
class MetricTable:
    status: CalculationStatus
    columns: list[Column]
    categories: list[tuple[Category, list[MetricRow]]]


def metric_table(
    session: Session,
    *,
    company_symbol: str,
    scope: StatementScope,
    frequency: Frequency,
    periods: int,
) -> MetricTable:
    """Every defined metric by fiscal period, from the latest stored run. Read only.

    Rows are the same for every company: a metric the run could not compute
    for a period is shown blocked, and one it never reached stays empty.
    """
    company = get_company_by_symbol(session, company_symbol)
    status = calculation_status(session, company_symbol=company.symbol, scope=scope)
    values = status.latest_run.values if status.latest_run else []
    year_end = company.fiscal_year_end_month
    shown = [
        v
        for v in values
        if v.period_type is not None
        and v.period_end is not None
        and in_frequency(v.period_type, v.period_end, frequency, year_end)
    ]
    # Duration and balance metrics for the same period end share a column.
    nominal = PeriodType.ANNUAL if frequency is Frequency.ANNUAL else PeriodType.QUARTER
    ends = sorted({v.period_end for v in shown if v.period_end}, reverse=True)[:periods]
    columns = [column(nominal, None, end, year_end) for end in ends]
    by_cell = {(v.metric_key, v.period_end): v for v in reversed(shown)}
    unplaced = {v.metric_key: v.reason for v in values if v.period_end is None}

    rows: dict[Category, list[MetricRow]] = {category: [] for category in Category}
    definitions: list[MetricDefinition | GrowthDefinition] = [*METRICS, *GROWTH]
    for definition in definitions:
        cells = [by_cell.get((definition.key, end)) for end in ends]
        rows[definition.category].append(
            MetricRow(
                definition.key,
                definition.name,
                definition.unit,
                definition.formula,
                cells,
                None if any(cells) else unplaced.get(definition.key),
            )
        )
    return MetricTable(status, columns, [(c, r) for c, r in rows.items() if r])
