"""Running calculations on a company's verified facts and storing the results."""

import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from finura.calculations.definitions import CALCULATION_VERSION
from finura.calculations.engine import (
    FactInput,
    FactSet,
    InputUsed,
    MetricResult,
    MetricStatus,
    calculate,
    input_fingerprint,
)
from finura.calculations.models import CalculationRun, MetricValue
from finura.companies.service import get_company_by_symbol
from finura.core.errors import NotFoundError
from finura.evidence.enums import EvidenceStatus
from finura.financials.enums import StatementScope
from finura.financials.models import FinancialFact


def verified_facts(session: Session, company_id: uuid.UUID, scope: StatementScope) -> FactSet:
    """Only ``verified`` facts: provisional, conflicted, stale or rejected facts never count."""
    facts = session.scalars(
        select(FinancialFact).where(
            FinancialFact.company_id == company_id,
            FinancialFact.statement_scope == scope,
            FinancialFact.validation_status == EvidenceStatus.VERIFIED,
        )
    )
    return FactSet(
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
    )


def _input_json(used: InputUsed) -> dict[str, Any]:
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
        inputs=[_input_json(i) for i in result.inputs],
    )


def run_calculations(
    session: Session, *, company_symbol: str, scope: StatementScope, actor: str
) -> tuple[CalculationRun, bool]:
    """Calculate every metric; returns the run and whether it was newly created."""
    company = get_company_by_symbol(session, company_symbol)
    facts = verified_facts(session, company.id, scope)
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
    latest_run: CalculationRun | None
    latest_is_current: bool
    """The latest run used exactly the current verified facts and calculation version."""


def calculation_status(
    session: Session, *, company_symbol: str, scope: StatementScope
) -> CalculationStatus:
    """The most recent stored run, and whether the verified facts have changed since. Read only."""
    company = get_company_by_symbol(session, company_symbol)
    facts = verified_facts(session, company.id, scope)
    latest = session.scalar(
        select(CalculationRun)
        .where(CalculationRun.company_id == company.id, CalculationRun.statement_scope == scope)
        .order_by(desc(CalculationRun.created_at))
        .limit(1)
    )
    return CalculationStatus(
        fact_count=len(facts.facts),
        latest_run=latest,
        latest_is_current=latest is not None
        and latest.calculation_version == CALCULATION_VERSION
        and latest.input_fingerprint == input_fingerprint(facts),
    )
