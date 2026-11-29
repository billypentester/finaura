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
from finura.dividends.quality import UNUSABLE_FOR_CALCULATION
from finura.financials.enums import StatementScope
from finura.market.models import MarketPrice
from finura.market.service import latest_final_price
from finura.sources.models import Source
from finura.valuation import defaults, intrinsic
from finura.valuation.engine import (
    VALUATION_VERSION,
    DividendInput,
    PriceInput,
    ValuationResult,
    valuation_fingerprint,
    value,
)
from finura.valuation.history import YearEndValuation, valuation_history
from finura.valuation.intrinsic import ModelResult, Sensitivity
from finura.valuation.models import ValuationModelRun, ValuationRun
from finura.valuation.schemas import ModelAssumptions, ValuationModelRunCreate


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
        if not UNUSABLE_FOR_CALCULATION & set(d.issues)
    )


def valuation_inputs(session: Session, company: Company, scope: StatementScope) -> ValuationInputs:
    return ValuationInputs(
        facts=calculation_inputs(session, company.id, scope),
        price=_price(session, company),
        dividends=_dividends(session, company),
        face_value=company.face_value,
    )


def _final_prices(session: Session, company: Company) -> list[PriceInput]:
    """Every stored final close, oldest first."""
    codes = {row.id: row.code for row in session.execute(select(Source.id, Source.code))}
    return [
        PriceInput(
            price_id=row.id,
            trade_date=row.trade_date,
            price=row.price,
            currency=row.currency,
            source=codes.get(row.source_id, str(row.source_id)),
        )
        for row in session.scalars(
            select(MarketPrice)
            .where(MarketPrice.company_id == company.id, MarketPrice.is_final.is_(True))
            .order_by(MarketPrice.trade_date)
        )
    ]


def year_end_valuations(
    session: Session, company: Company, scope: StatementScope
) -> list[YearEndValuation]:
    """The company's multiples at its last fiscal year ends, newest first; none without prices."""
    prices = _final_prices(session, company)
    if not prices:
        return []
    return valuation_history(
        calculation_inputs(session, company.id, scope),
        prices=prices,
        dividends=_dividends(session, company),
        face_value=company.face_value,
        fiscal_year_end_month=company.fiscal_year_end_month,
        before=prices[-1].trade_date,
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


def _model_result_json(result: ModelResult) -> dict[str, Any]:
    period = intrinsic.period_of(result.inputs)
    period_type, start, end = period if period else (None, None, None)
    breakdown = result.breakdown
    return {
        "model": result.model.value,
        "scenario": result.scenario.value,
        "name": result.name,
        "formula": result.formula,
        "status": result.status.value,
        "period_type": period_type.value if period_type else None,
        "period_start": start.isoformat() if start else None,
        "period_end": end.isoformat() if end else None,
        "value_per_share": _text(result.value_per_share),
        "difference_to_price": _text(result.difference_to_price),
        "breakdown": None
        if breakdown is None
        else {
            "base": str(breakdown.base),
            "present_value_forecast": str(breakdown.present_value_forecast),
            "present_value_terminal": str(breakdown.present_value_terminal),
            "equity_value": _text(breakdown.equity_value),
        },
        "reason_code": result.reason_code,
        "reason": result.reason,
        "provisional": result.provisional,
        "inputs": [input_json(i) for i in result.inputs],
    }


def _text(value: Decimal | None) -> str | None:
    return str(value) if value is not None else None


def _sensitivity_json(table: Sensitivity) -> dict[str, Any]:
    return {
        "model": table.model.value,
        "cost_of_equity": [str(r) for r in table.cost_of_equity],
        "terminal_growth_rate": [str(g) for g in table.terminal_growth_rate],
        "values": [[_text(v) for v in row] for row in table.values],
    }


def market_default_assumptions(
    session: Session, *, company_symbol: str, scope: StatementScope
) -> ValuationModelRunCreate:
    """The market defaults for the company, with its own average payout in the scope."""
    company = get_company_by_symbol(session, company_symbol)
    if company.face_value is None:
        raise DomainValidationError(
            f"{company.symbol}'s face value is not recorded, so its payout cannot be worked out"
        )
    analysis = dividends.dividend_analysis(session, company.symbol, scope).analysis
    return defaults.market_defaults(analysis)


def run_valuation_models(
    session: Session,
    *,
    company_symbol: str,
    scope: StatementScope,
    request: ValuationModelRunCreate,
    actor: str,
) -> tuple[ValuationModelRun, bool]:
    """Value the company with the owner's assumptions at its latest final price.

    Returns the run and whether it is new: the same price, inputs and
    assumptions return the stored run (with its original note).
    """
    company = get_company_by_symbol(session, company_symbol)
    assumptions = request.to_assumptions()
    inputs = valuation_inputs(session, company, scope)
    fingerprint = intrinsic.model_fingerprint(
        inputs.facts, price=inputs.price, face_value=inputs.face_value, assumptions=assumptions
    )
    same_inputs = select(ValuationModelRun).where(
        ValuationModelRun.company_id == company.id,
        ValuationModelRun.statement_scope == scope,
        ValuationModelRun.model_version == intrinsic.MODEL_VERSION,
        ValuationModelRun.input_fingerprint == fingerprint,
    )
    existing = session.scalar(same_inputs)
    if existing is not None:
        return existing, False

    valuation = intrinsic.value_models(
        inputs.facts,
        price=inputs.price,
        face_value=inputs.face_value,
        fiscal_year_end_month=company.fiscal_year_end_month,
        assumptions=assumptions,
    )
    results = valuation.results
    run = ValuationModelRun(
        company_id=company.id,
        statement_scope=scope,
        model_version=intrinsic.MODEL_VERSION,
        input_fingerprint=fingerprint,
        price_id=inputs.price.price_id,
        price_date=inputs.price.trade_date,
        price=inputs.price.price,
        currency=inputs.price.currency,
        price_source=inputs.price.source,
        assumptions=request.model_dump(mode="json", exclude={"note"}),
        note=request.note,
        computed_count=sum(r.status is MetricStatus.COMPUTED for r in results),
        blocked_count=sum(r.status is MetricStatus.BLOCKED for r in results),
        provisional_count=sum(r.provisional for r in results),
        created_by=actor,
        results=[_model_result_json(r) for r in results],
        sensitivities=[_sensitivity_json(s) for s in valuation.sensitivities],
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
class ValuationModelStatus:
    latest_run: ValuationModelRun | None
    latest_is_current: bool
    """The latest run used the current price, inputs and model version."""


def valuation_model_status(
    session: Session, *, company_symbol: str, scope: StatementScope
) -> ValuationModelStatus:
    """The most recent stored model run, and whether its inputs have changed since. Read only."""
    company = get_company_by_symbol(session, company_symbol)
    latest = session.scalar(
        select(ValuationModelRun)
        .where(
            ValuationModelRun.company_id == company.id, ValuationModelRun.statement_scope == scope
        )
        .order_by(desc(ValuationModelRun.created_at))
        .limit(1)
    )
    if latest is None or latest.model_version != intrinsic.MODEL_VERSION:
        return ValuationModelStatus(latest, False)
    assumptions = ModelAssumptions.model_validate(latest.assumptions).to_assumptions()
    try:
        inputs = valuation_inputs(session, company, scope)
    except DomainValidationError:  # no price any more: the run cannot be current
        return ValuationModelStatus(latest, False)
    current = intrinsic.model_fingerprint(
        inputs.facts, price=inputs.price, face_value=inputs.face_value, assumptions=assumptions
    )
    return ValuationModelStatus(latest, latest.input_fingerprint == current)
