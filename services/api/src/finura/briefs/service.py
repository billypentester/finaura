"""The company brief: statements, metrics, valuation, dividends and price in one read.

Everything comes from what Finura already stores: verified facts, third-party
figures standing in for missing ones (marked as such), and the latest stored
calculation and valuation runs. Nothing is calculated, fetched or estimated
here and nothing is written; a run that is out of date is reported as a caveat
rather than refreshed. Statements use the standard templates, so every company
of a sector has the same lines, and each figure names the document page or
source it came from.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from finura.briefs.schemas import (
    BriefCaveat,
    BriefCompany,
    BriefCoverage,
    BriefLine,
    BriefMetric,
    BriefMetrics,
    BriefModelInput,
    BriefModelValue,
    BriefPeer,
    BriefPrice,
    BriefStatement,
    BriefValuation,
    BriefValuationItem,
    BriefValuationModels,
    BriefValuationYear,
    BriefValue,
    CaveatCode,
    CompanyBriefRead,
    ScopeBasis,
    ValueBasis,
)
from finura.calculations.definitions import Category
from finura.calculations.engine import MetricStatus
from finura.calculations.models import MetricValue
from finura.calculations.service import calculation_status
from finura.companies.models import Company
from finura.companies.service import get_company_by_symbol
from finura.db.base import utc_now
from finura.dividends import service as dividends
from finura.dividends.analysis import Attribution
from finura.dividends.schemas import DividendAnalysisRead, DividendRead
from finura.evidence.enums import EvidenceStatus
from finura.evidence.models import SourceDocument
from finura.financials.enums import FactUnit, PeriodType, StatementScope
from finura.financials.fiscal import Frequency, fiscal_label
from finura.financials.models import FinancialFact
from finura.financials.schemas import ColumnRead
from finura.financials.statements import DEFAULT_PERIODS, Cell, StatementKind, build_statement
from finura.ingestion.models import CandidateFact, CandidateStatus
from finura.market.service import latest_final_price
from finura.normalization.taxonomy import CONCEPTS_BY_KEY
from finura.sources.models import Source
from finura.valuation.engine import ValuationResult
from finura.valuation.history import YearEndValuation
from finura.valuation.intrinsic import MODEL_NAMES
from finura.valuation.schemas import (
    ModelRunAssumptionsRead,
    ModelStalenessRead,
    ModelValueRead,
    SensitivityRead,
    ValuationValueRead,
)
from finura.valuation.service import (
    valuation_model_status,
    valuation_status,
    year_end_valuations,
)

BRIEF_VERSION = "brief-0.7.0"
DIVIDEND_EVENTS = 8
DISCLAIMER = (
    "Research data, not investment advice. Finura does not issue buy, hold or sell recommendations."
)

# For a metric's latest value: a quarter before a cumulative period ending on the same date.
_PERIOD_PREFERENCE = {
    PeriodType.QUARTER: 0,
    PeriodType.INSTANT: 1,
    PeriodType.YEAR_TO_DATE: 2,
    PeriodType.ANNUAL: 3,
}
# Model inputs the engine derives rather than reads from a statement line.
_DERIVED_UNITS = {"eps_trailing_twelve_months": FactUnit.MONETARY_PER_SHARE}


@dataclass(frozen=True)
class VerifiedScope:
    count: int
    latest_period_end: date | None


def _verified(session: Session, company: Company) -> dict[StatementScope, VerifiedScope]:
    rows = session.execute(
        select(FinancialFact.statement_scope, func.count(), func.max(FinancialFact.period_end))
        .where(
            FinancialFact.company_id == company.id,
            FinancialFact.validation_status == EvidenceStatus.VERIFIED,
        )
        .group_by(FinancialFact.statement_scope)
    )
    found = dict.fromkeys(StatementScope, VerifiedScope(0, None))
    found.update(
        {StatementScope(scope): VerifiedScope(count, latest) for scope, count, latest in rows}
    )
    return found


def preferred_scope(verified: dict[StatementScope, VerifiedScope]) -> StatementScope:
    """The scope whose verified facts reach the latest period, then the one with more of
    them; consolidated when equal. A scope that stopped being verified a year ago must
    not hide the current results."""

    def rank(scope: StatementScope) -> tuple[date, int]:
        found = verified[scope]
        return (found.latest_period_end or date.min, found.count)

    if rank(StatementScope.UNCONSOLIDATED) > rank(StatementScope.CONSOLIDATED):
        return StatementScope.UNCONSOLIDATED
    return StatementScope.CONSOLIDATED


def _coverage(
    session: Session, company: Company, scope: StatementScope, verified: VerifiedScope
) -> BriefCoverage:
    undecided = dict(
        session.execute(
            select(CandidateFact.status, func.count())
            .where(
                CandidateFact.company_id == company.id,
                CandidateFact.statement_scope == scope,
                CandidateFact.status.in_((CandidateStatus.PENDING_REVIEW, CandidateStatus.BLOCKED)),
            )
            .group_by(CandidateFact.status)
        ).all()
    )
    documents = session.scalar(
        select(func.count())
        .select_from(SourceDocument)
        .where(SourceDocument.company_id == company.id)
    )
    return BriefCoverage(
        verified_facts=verified.count,
        latest_period_end=verified.latest_period_end,
        pending_review=undecided.get(CandidateStatus.PENDING_REVIEW, 0),
        blocked=undecided.get(CandidateStatus.BLOCKED, 0),
        documents=documents or 0,
    )


def _value(found: Cell | None) -> BriefValue | None:
    if found is None:
        return None
    if found.fact is not None:
        return BriefValue(
            value=found.value,
            unit=found.unit,
            basis=ValueBasis.VERIFIED,
            fact_id=found.fact.id,
            document_id=found.fact.source_document_id,
            page_number=found.fact.page_number,
            source=None,
            scope_confirmed=None,
        )
    if found.third_party is not None:
        return BriefValue(
            value=found.value,
            unit=found.unit,
            basis=ValueBasis.THIRD_PARTY,
            fact_id=None,
            document_id=None,
            page_number=None,
            source=found.third_party.source.code,
            scope_confirmed=found.third_party.scope_confirmed,
        )
    return None


def _statement(
    session: Session,
    company: Company,
    kind: StatementKind,
    scope: StatementScope,
    frequency: Frequency,
) -> BriefStatement:
    table = build_statement(
        session,
        company,
        kind,
        scope=scope,
        frequency=frequency,
        periods=DEFAULT_PERIODS[frequency],
    )
    return BriefStatement(
        statement=kind,
        title=table.template.title,
        frequency=frequency,
        columns=[ColumnRead.model_validate(c) for c in table.columns],
        lines=[
            BriefLine(
                key=line.line.key,
                label=line.line.label,
                section=section.title,
                emphasis=line.line.emphasis,
                values=[_value(c) for c in line.cells],
            )
            for section in table.sections
            for line in section.lines
        ],
    )


def _latest_values(values: list[MetricValue]) -> list[MetricValue]:
    """Each metric's computed value for its most recent period, in run order."""
    best: dict[str, MetricValue] = {}
    for value in values:
        if value.status is not MetricStatus.COMPUTED or value.period_end is None:
            continue
        current = best.get(value.metric_key)
        if current is None or _recency(value) > _recency(current):
            best[value.metric_key] = value
    return list(best.values())


def _recency(value: MetricValue) -> tuple[date, int]:
    return (
        value.period_end or date.min,
        -_PERIOD_PREFERENCE[value.period_type or PeriodType.ANNUAL],
    )


def _metrics(session: Session, company: Company, scope: StatementScope) -> BriefMetrics | None:
    status = calculation_status(session, company_symbol=company.symbol, scope=scope)
    run = status.latest_run
    if run is None:
        return None
    year_end = company.fiscal_year_end_month
    items = []
    for value in _latest_values(run.values):
        if value.period_end is None or value.value is None:  # never for computed values
            continue
        items.append(
            BriefMetric(
                key=value.metric_key,
                name=value.name,
                category=Category(value.category),
                unit=value.unit,
                period_type=value.period_type,
                period_start=value.period_start,
                period_end=value.period_end,
                period_label=fiscal_label(
                    value.period_type or PeriodType.INSTANT,
                    value.period_start,
                    value.period_end,
                    year_end,
                ),
                value=value.value,
                provisional=value.provisional,
            )
        )
    return BriefMetrics(
        run_id=run.id,
        calculation_version=run.calculation_version,
        created_at=run.created_at,
        latest_is_current=status.latest_is_current,
        items=items,
    )


def _valuation(session: Session, company: Company, scope: StatementScope) -> BriefValuation | None:
    status = valuation_status(session, company_symbol=company.symbol, scope=scope)
    run = status.latest_run
    if run is None:
        return None
    results = [ValuationValueRead.model_validate(r) for r in run.results]
    return BriefValuation(
        run_id=run.id,
        valuation_version=run.valuation_version,
        price_date=run.price_date,
        price=run.price,
        latest_is_current=status.latest_is_current,
        items=[_valuation_item(r, company.fiscal_year_end_month) for r in results],
    )


def _period_label(
    period_type: PeriodType, start: date | None, end: date, year_end_month: int
) -> str:
    """A valuation input's period: a balance-sheet date, twelve months to a date that does
    not end a fiscal year (trailing figures), or the fiscal year or quarter."""
    if period_type is PeriodType.INSTANT:
        return f"at {end.isoformat()}"
    if period_type is PeriodType.ANNUAL and end.month != year_end_month:
        return f"12 months to {end.isoformat()}"
    return fiscal_label(period_type, start, end, year_end_month)


def _valuation_item(
    result: ValuationValueRead | ValuationResult, year_end_month: int
) -> BriefValuationItem:
    if isinstance(result, ValuationResult):
        period_type, start, end = result.period or (None, None, None)
    else:
        period_type, start, end = result.period_type, result.period_start, result.period_end
    return BriefValuationItem(
        key=result.key,
        name=result.name,
        unit=result.unit,
        status=result.status,
        value=result.value,
        reason=result.reason,
        provisional=result.provisional,
        period_type=period_type,
        period_start=start,
        period_end=end,
        period_label=(
            _period_label(period_type, start, end, year_end_month)
            if period_type is not None and end is not None
            else None
        ),
    )


def _valuation_history(
    session: Session, company: Company, scope: StatementScope
) -> list[BriefValuationYear]:
    def year(found: YearEndValuation) -> BriefValuationYear:
        return BriefValuationYear(
            fiscal_year=found.year.label,
            period_end=found.year.end,
            price_date=found.price.trade_date,
            price=found.price.price,
            items=[
                _valuation_item(result, company.fiscal_year_end_month) for result in found.results
            ],
        )

    return [year(found) for found in year_end_valuations(session, company, scope)]


def _peers(session: Session, company: Company) -> list[BriefPeer]:
    peers = session.scalars(
        select(Company)
        .where(Company.sector_code == company.sector_code, Company.id != company.id)
        .order_by(Company.symbol)
    )
    found: list[BriefPeer] = []
    for peer in peers:
        scope = preferred_scope(_verified(session, peer))
        found.append(
            BriefPeer(
                symbol=peer.symbol,
                name=peer.name,
                statement_scope=scope,
                valuation=_valuation(session, peer, scope),
            )
        )
    return found


def _valuation_models(
    session: Session, company: Company, scope: StatementScope
) -> BriefValuationModels | None:
    status = valuation_model_status(session, company_symbol=company.symbol, scope=scope)
    run = status.latest_run
    if run is None:
        return None
    year_end = company.fiscal_year_end_month
    return BriefValuationModels(
        run_id=run.id,
        model_version=run.model_version,
        price_date=run.price_date,
        price=run.price,
        latest_is_current=status.latest_is_current,
        stale_reasons=[ModelStalenessRead.model_validate(s) for s in status.stale_reasons],
        assumptions=ModelRunAssumptionsRead.model_validate(run.assumptions),
        note=run.note,
        items=[
            BriefModelValue(
                model=r.model,
                scenario=r.scenario,
                name=r.name,
                status=r.status,
                value_per_share=r.value_per_share,
                difference_to_price=r.difference_to_price,
                reason=r.reason,
                provisional=r.provisional,
                period_type=r.period_type,
                period_start=r.period_start,
                period_end=r.period_end,
                period_label=(
                    r.fcf_base.label
                    if r.fcf_base is not None
                    else _period_label(r.period_type, r.period_start, r.period_end, year_end)
                    if r.period_type is not None and r.period_end is not None
                    else None
                ),
                breakdown=r.breakdown,
                inputs=[_model_input(i, year_end) for i in r.inputs],
                base_method=r.base_method,
                primary=r.primary,
                fcf_base=r.fcf_base,
            )
            for r in (ModelValueRead.model_validate(v) for v in run.results)
        ],
        sensitivities=[SensitivityRead.model_validate(s) for s in run.sensitivities],
    )


def _model_input(stored: dict[str, Any], year_end_month: int) -> BriefModelInput:
    """One stored model input (``calculations.service.input_json``), typed and labelled."""
    concept = str(stored["concept"])
    found = CONCEPTS_BY_KEY.get(concept)
    period_type = PeriodType(stored["period_type"])
    start = date.fromisoformat(stored["period_start"]) if stored["period_start"] else None
    end = date.fromisoformat(stored["period_end"])
    return BriefModelInput(
        concept=concept,
        unit=found.unit if found else _DERIVED_UNITS.get(concept, FactUnit.MONETARY),
        value=Decimal(stored["value"]),
        period_type=period_type,
        period_start=start,
        period_end=end,
        period_label=_period_label(period_type, start, end, year_end_month),
        derived_from=stored["derived_from"],
        third_party_sources=list(stored["third_party_sources"]),
    )


def _dividend_analysis(
    session: Session, company: Company, scope: StatementScope
) -> DividendAnalysisRead | None:
    if company.face_value is None:
        return None
    return DividendAnalysisRead.from_result(
        scope, dividends.dividend_analysis(session, company.symbol, scope)
    )


def _price(session: Session, company: Company) -> BriefPrice | None:
    price = latest_final_price(session, company.id)
    if price is None:
        return None
    source = session.get_one(Source, price.source_id)
    return BriefPrice(
        trade_date=price.trade_date,
        price=price.price,
        currency=price.currency,
        source=source.code,
    )


def _data_caveats(coverage: BriefCoverage, statements: list[BriefStatement]) -> list[BriefCaveat]:
    """What the brief's facts do not cover."""
    caveats: list[BriefCaveat] = []
    if not coverage.verified_facts:
        caveats.append(
            _caveat(CaveatCode.NO_VERIFIED_FACTS, "No verified facts in this scope yet.")
        )
    if coverage.pending_review:
        caveats.append(
            _caveat(
                CaveatCode.VALUES_PENDING_REVIEW,
                f"{coverage.pending_review} extracted values in this scope await review "
                "and are not used.",
            )
        )
    values = [
        (statement.statement, value)
        for statement in statements
        for line in statement.lines
        for value in line.values
        if value is not None
    ]
    shown = {kind for kind, _ in values}
    caveats += [
        _caveat(
            CaveatCode.STATEMENT_WITHOUT_FIGURES,
            f"The {kind.value.replace('_', ' ')} has no figures in this scope.",
        )
        for kind in StatementKind
        if kind not in shown
    ]
    third_party = sum(1 for _, value in values if value.basis is ValueBasis.THIRD_PARTY)
    if third_party:
        caveats.append(
            _caveat(
                CaveatCode.THIRD_PARTY_FIGURES,
                f"{third_party} statement figures are third-party, standing in where no "
                "verified fact exists.",
            )
        )
    return caveats


def _run_caveats(
    metrics: BriefMetrics | None,
    price: BriefPrice | None,
    valuation: BriefValuation | None,
    dividend_events: list[DividendRead],
) -> list[BriefCaveat]:
    """What is missing, out of date or third-party in the stored runs and market data."""
    caveats: list[BriefCaveat] = []
    if metrics is None:
        caveats.append(
            _caveat(
                CaveatCode.NO_CALCULATION_RUN, "Metrics have not been calculated in this scope."
            )
        )
    elif not metrics.latest_is_current:
        caveats.append(
            _caveat(
                CaveatCode.CALCULATION_RUN_OUT_OF_DATE,
                "The facts or calculation rules changed after the latest metric run.",
            )
        )
    provisional = sum(1 for m in metrics.items if m.provisional) if metrics else 0
    if metrics and provisional:
        caveats.append(
            _caveat(
                CaveatCode.PROVISIONAL_METRICS,
                f"{provisional} of {len(metrics.items)} latest metric values use "
                "third-party figures.",
            )
        )
    if price is None:
        caveats.append(_caveat(CaveatCode.NO_PRICE, "No final share price is stored."))
    if valuation is None:
        caveats.append(_caveat(CaveatCode.NO_VALUATION_RUN, "No valuation run in this scope."))
    elif not valuation.latest_is_current:
        caveats.append(
            _caveat(
                CaveatCode.VALUATION_RUN_OUT_OF_DATE,
                "The price or inputs changed after the latest valuation run.",
            )
        )
    flagged = sum(1 for d in dividend_events if d.issues)
    if flagged:
        caveats.append(
            _caveat(
                CaveatCode.DIVIDEND_ISSUES,
                f"{flagged} of the {len(dividend_events)} dividend events shown have data issues.",
            )
        )
    return caveats


def _analysis_caveats(
    models: BriefValuationModels | None, dividend_analysis: DividendAnalysisRead | None
) -> list[BriefCaveat]:
    """What the intrinsic-value models and the dividend analysis lack."""
    caveats: list[BriefCaveat] = []
    if models is None:
        caveats.append(
            _caveat(
                CaveatCode.NO_VALUATION_MODEL_RUN,
                "No discounted cash flow or dividend discount run in this scope.",
            )
        )
    elif not models.latest_is_current:
        reasons = "; ".join(
            f"{' and '.join(MODEL_NAMES[m].lower() for m in s.models)}: {s.message}"
            for s in models.stale_reasons
        )
        caveats.append(
            _caveat(
                CaveatCode.VALUATION_MODEL_RUN_OUT_OF_DATE,
                f"The latest discounted cash flow and dividend discount run is out of date "
                f"({reasons}).",
            )
        )
    unmatched = [
        y.fiscal_year
        for y in (dividend_analysis.years if dividend_analysis else [])
        if y.attribution is Attribution.UNMATCHED
    ]
    if unmatched:
        caveats.append(
            _caveat(
                CaveatCode.DIVIDEND_YEARS_UNMATCHED,
                f"The dividends of {', '.join(unmatched)} could not be matched to the "
                "source's totals, so nothing is calculated for those years.",
            )
        )
    return caveats


def _caveat(code: CaveatCode, message: str) -> BriefCaveat:
    return BriefCaveat(code=code, message=message)


def company_brief(
    session: Session, *, company_symbol: str, scope: StatementScope | None
) -> CompanyBriefRead:
    """The company's record in one scope (``preferred_scope`` when not given)."""
    company = get_company_by_symbol(session, company_symbol)
    verified = _verified(session, company)
    chosen = scope or preferred_scope(verified)
    coverage = _coverage(session, company, chosen, verified[chosen])
    statements = [
        _statement(session, company, kind, chosen, frequency)
        for kind in StatementKind
        for frequency in (Frequency.ANNUAL, Frequency.QUARTERLY)
    ]
    metrics = _metrics(session, company, chosen)
    price = _price(session, company)
    valuation = _valuation(session, company, chosen)
    models = _valuation_models(session, company, chosen)
    dividend_analysis = _dividend_analysis(session, company, chosen)
    source = dividends.dividend_source(session)
    dividend_events = [
        DividendRead.from_assessed(d)
        for d in dividends.stored_dividends(session, company.id, source.id)[:DIVIDEND_EVENTS]
    ]
    return CompanyBriefRead(
        brief_version=BRIEF_VERSION,
        generated_at=utc_now(),
        company=BriefCompany(
            symbol=company.symbol,
            name=company.name,
            sector_code=company.sector_code,
            sector_name=company.sector.name,
            fiscal_year_end_month=company.fiscal_year_end_month,
            reporting_currency=company.reporting_currency,
            face_value=company.face_value,
        ),
        statement_scope=chosen,
        scope_basis=ScopeBasis.REQUESTED if scope else ScopeBasis.LATEST_VERIFIED,
        currency=company.reporting_currency,
        coverage=coverage,
        price=price,
        statements=statements,
        metrics=metrics,
        valuation=valuation,
        valuation_history=_valuation_history(session, company, chosen),
        peers=_peers(session, company),
        valuation_models=models,
        dividend_analysis=dividend_analysis,
        dividend_source=source.code,
        dividends=dividend_events,
        caveats=[
            *_data_caveats(coverage, statements),
            *_run_caveats(metrics, price, valuation, dividend_events),
            *_analysis_caveats(models, dividend_analysis),
        ],
        disclaimer=DISCLAIMER,
    )
