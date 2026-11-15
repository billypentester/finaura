"""Valuing a company at its latest final share price and storing the result."""

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from finura.calculations.engine import FactSet, MetricStatus
from finura.calculations.service import calculation_inputs, input_json
from finura.companies.models import Company
from finura.companies.service import get_company_by_symbol
from finura.core.errors import DomainValidationError
from finura.dividends import service as dividends
from finura.dividends.quality import DividendIssue
from finura.financials.enums import StatementScope
from finura.market.service import latest_final_price
from finura.sources.models import Source
from finura.valuation.engine import (
    VALUATION_VERSION,
    DividendInput,
    PriceInput,
    ValuationResult,
    valuation_fingerprint,
    value,
)
from finura.valuation.models import ValuationRun

# Dividends a yield never counts: no real ex-date, or likely listed twice.
_UNUSABLE = {DividendIssue.YEAR_ONLY_DATE, DividendIssue.POSSIBLE_DUPLICATE}


@dataclass(frozen=True)
class ValuationInputs:
    facts: FactSet
    price: PriceInput
    dividends: tuple[DividendInput, ...]
    face_value: Decimal | None

    @property
    def fingerprint(self) -> str:
        return valuation_fingerprint(
            self.facts, price=self.price, dividends=self.dividends, face_value=self.face_value
        )


def _price(session: Session, company: Company) -> PriceInput:
    latest = latest_final_price(session, company.id)
    if latest is None:
        raise DomainValidationError(
            f"no final share price is stored for {company.symbol}; refresh prices first"
        )
    source = session.get(Source, latest.source_id)
    return PriceInput(
        price_id=latest.id,
        trade_date=latest.trade_date,
        price=latest.price,
        currency=latest.currency,
        source=source.code if source else str(latest.source_id),
    )


def _dividends(session: Session, company: Company) -> tuple[DividendInput, ...]:
    source = session.scalar(select(Source).where(Source.code == dividends.SOURCE_CODE))
    if source is None:
        return ()
    return tuple(
        DividendInput(
            event_id=d.event.id,
            ex_date=d.event.ex_date,
            dividend_per_share=d.event.dividend_per_share,
            source=source.code,
        )
        for d in dividends.stored_dividends(session, company.id, source.id)
        if not _UNUSABLE & set(d.issues)
    )


def valuation_inputs(session: Session, company: Company, scope: StatementScope) -> ValuationInputs:
    return ValuationInputs(
        facts=calculation_inputs(session, company.id, scope),
        price=_price(session, company),
        dividends=_dividends(session, company),
        face_value=company.face_value,
    )


def _result_json(result: ValuationResult) -> dict[str, Any]:
    period_type, start, end = result.period if result.period else (None, None, None)
    return {
        "key": result.key,
        "name": result.name,
        "unit": result.unit.value,
        "formula": result.formula,
        "status": result.status.value,
        "period_type": period_type.value if period_type else None,
        "period_start": start.isoformat() if start else None,
        "period_end": end.isoformat() if end else None,
        "value": str(result.value) if result.value is not None else None,
        "reason_code": result.reason_code,
        "reason": result.reason,
        "provisional": result.provisional,
        "inputs": [input_json(i) for i in result.inputs],
        "dividends": [
            {
                "event_id": str(d.event_id),
                "ex_date": d.ex_date.isoformat(),
                "dividend_per_share": str(d.dividend_per_share),
                "source": d.source,
            }
            for d in result.dividends
        ],
    }


def run_valuation(
    session: Session, *, company_symbol: str, scope: StatementScope, actor: str
) -> tuple[ValuationRun, bool]:
    """Value the company at its latest final price; returns the run and whether it is new."""
    company = get_company_by_symbol(session, company_symbol)
    inputs = valuation_inputs(session, company, scope)
    fingerprint = inputs.fingerprint
    same_inputs = select(ValuationRun).where(
        ValuationRun.company_id == company.id,
        ValuationRun.statement_scope == scope,
        ValuationRun.valuation_version == VALUATION_VERSION,
        ValuationRun.input_fingerprint == fingerprint,
    )
    existing = session.scalar(same_inputs)
    if existing is not None:
        return existing, False

    results = value(
        inputs.facts,
        price=inputs.price,
        dividends=inputs.dividends,
        face_value=inputs.face_value,
        fiscal_year_end_month=company.fiscal_year_end_month,
    )
    run = ValuationRun(
        company_id=company.id,
        statement_scope=scope,
        valuation_version=VALUATION_VERSION,
        input_fingerprint=fingerprint,
        price_id=inputs.price.price_id,
        price_date=inputs.price.trade_date,
        price=inputs.price.price,
        currency=inputs.price.currency,
        price_source=inputs.price.source,
        computed_count=sum(r.status is MetricStatus.COMPUTED for r in results),
        blocked_count=sum(r.status is MetricStatus.BLOCKED for r in results),
        provisional_count=sum(r.provisional for r in results),
        created_by=actor,
        results=[_result_json(r) for r in results],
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


@dataclass(frozen=True)
class ValuationStatus:
    latest_run: ValuationRun | None
    latest_is_current: bool
    """The latest run used the current price, inputs and valuation version."""


def valuation_status(
    session: Session, *, company_symbol: str, scope: StatementScope
) -> ValuationStatus:
    """The most recent stored run, and whether its inputs have changed since. Read only."""
    company = get_company_by_symbol(session, company_symbol)
    latest = session.scalar(
        select(ValuationRun)
        .where(ValuationRun.company_id == company.id, ValuationRun.statement_scope == scope)
        .order_by(desc(ValuationRun.created_at))
        .limit(1)
    )
    if latest is None or latest.valuation_version != VALUATION_VERSION:
        return ValuationStatus(latest, False)
    try:
        current = valuation_inputs(session, company, scope).fingerprint
    except DomainValidationError:  # no price any more: the run cannot be current
        return ValuationStatus(latest, False)
    return ValuationStatus(latest, latest.input_fingerprint == current)
