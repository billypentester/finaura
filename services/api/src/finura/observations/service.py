"""Storing third-party observations and comparing our values with them."""

import logging
import re
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Protocol

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from finura.companies.service import get_company_by_symbol
from finura.core.config import Settings
from finura.core.errors import DomainValidationError, NotFoundError, PermissionDeniedError
from finura.evidence.enums import EvidenceStatus
from finura.financials.enums import MONETARY_UNITS, PeriodType, StatementScope
from finura.financials.models import FinancialFact
from finura.ingestion.models import CandidateFact, CandidateStatus
from finura.observations import periods
from finura.observations.models import ExternalObservation
from finura.observations.types import (
    CheckStatus,
    ExternalDataError,
    PeriodKind,
    ReportedValue,
    SourcePage,
)
from finura.sources import pypsx, scstrade, stockanalysis
from finura.sources.models import AccessPolicy, Source

logger = logging.getLogger(__name__)

Fetcher = Callable[[str, Settings, httpx.BaseTransport | None], SourcePage]


def _scstrade(symbol: str, settings: Settings, transport: httpx.BaseTransport | None) -> SourcePage:
    return scstrade.fetch_page(
        symbol,
        base_url=settings.scstrade_base_url,
        timeout_seconds=settings.external_data_timeout_seconds,
        retries=settings.external_data_retries,
        transport=transport,
    )


def _stockanalysis(
    symbol: str, settings: Settings, transport: httpx.BaseTransport | None
) -> SourcePage:
    return stockanalysis.fetch_page(
        symbol,
        base_url=settings.stockanalysis_base_url,
        timeout_seconds=settings.external_data_timeout_seconds,
        retries=settings.external_data_retries,
        transport=transport,
    )


def _pypsx(symbol: str, settings: Settings, transport: httpx.BaseTransport | None) -> SourcePage:
    secret = settings.pypsx_secret_key.get_secret_value() if settings.pypsx_secret_key else ""
    if not settings.pypsx_key_id or not secret:
        raise ExternalDataError(
            "pyPSX needs an API key pair (FINURA_PYPSX_KEY_ID and FINURA_PYPSX_SECRET_KEY)"
        )
    return pypsx.fetch_page(
        symbol,
        base_url=settings.pypsx_base_url,
        key_id=settings.pypsx_key_id,
        secret_key=secret,
        timeout_seconds=settings.external_data_timeout_seconds,
        retries=settings.external_data_retries,
        transport=transport,
    )


FETCHERS: dict[str, Fetcher] = {
    scstrade.SOURCE_CODE: _scstrade,
    stockanalysis.SOURCE_CODE: _stockanalysis,
    pypsx.SOURCE_CODE: _pypsx,
}


def fetch(
    source_code: str,
    symbol: str,
    settings: Settings,
    transport: httpx.BaseTransport | None = None,
) -> SourcePage:
    fetcher = FETCHERS.get(source_code)
    if fetcher is None:
        raise DomainValidationError(
            f"unknown source '{source_code}'; expected one of {', '.join(sorted(FETCHERS))}"
        )
    return fetcher(symbol, settings, transport)


def permitted_source(session: Session, code: str) -> Source:
    source = session.scalar(select(Source).where(Source.code == code))
    if source is None:
        raise NotFoundError(f"source '{code}' is not registered; run `finura.cli seed`")
    if source.access_policy is not AccessPolicy.PERMITTED:
        raise PermissionDeniedError(
            f"source '{source.code}' may not be used: policy is {source.access_policy.value}"
        )
    return source


@dataclass
class RefreshSummary:
    source: str
    symbol: str
    source_url: str
    retrieved_at: datetime
    received: int = 0
    mapped: int = 0
    inserted: int = 0
    updated: int = 0
    unchanged: int = 0
    inconsistent: list[str] = field(default_factory=list)
    """Items the source reports twice for one period with different values (not stored)."""


def _period(value: ReportedValue, year_end_month: int) -> periods.Period:
    convert = periods.instant if value.kind is PeriodKind.INSTANT else periods.duration
    return convert(value.fiscal_year, value.fiscal_period, year_end_month)


_Key = tuple[str, PeriodType, date]


def refresh_observations(
    session: Session,
    symbol: str,
    source_code: str,
    *,
    settings: Settings,
    actor: str,
    transport: httpx.BaseTransport | None = None,
) -> RefreshSummary:
    """Fetch a company's figures from a source and store them as observations."""
    company = get_company_by_symbol(session, symbol)
    source = permitted_source(session, source_code)
    page = fetch(source.code, company.symbol, settings, transport)
    summary = RefreshSummary(
        source=source.code,
        symbol=company.symbol,
        source_url=page.url,
        retrieved_at=page.retrieved_at,
        received=len(page.values),
        mapped=sum(v.concept is not None for v in page.values),
    )

    # The same item can be reported twice for one date (a balance at Q4 and at FY).
    reported: dict[_Key, tuple[ReportedValue, periods.Period]] = {}
    conflicting: set[_Key] = set()
    for value in page.values:
        period = _period(value, company.fiscal_year_end_month)
        key = (value.field, period.period_type, period.end)
        previous = reported.get(key)
        if previous is not None and previous[0].value != value.value:
            conflicting.add(key)
        reported.setdefault(key, (value, period))
    for key in sorted(conflicting, key=str):
        del reported[key]
        summary.inconsistent.append(f"{key[0]} at {key[2].isoformat()}")

    stored = {
        (o.source_field, o.period_type, o.period_end): o
        for o in session.scalars(
            select(ExternalObservation).where(
                ExternalObservation.company_id == company.id,
                ExternalObservation.source_id == source.id,
            )
        )
    }
    for key, (value, period) in reported.items():
        fields = {
            "source_label": value.label,
            "concept": value.concept,
            "period_start": period.start,
            "fiscal_label": f"FY{value.fiscal_year}"
            + ("" if value.fiscal_period == "FY" else f" {value.fiscal_period}"),
            "value": value.value,
            "unit": value.unit,
            "currency": "PKR" if value.unit in MONETARY_UNITS else None,
            "precision": value.precision,
            "note": value.note,
            "statement_scope": value.scope,
        }
        observation = stored.get(key)
        if observation is None:
            session.add(
                ExternalObservation(
                    company_id=company.id,
                    source_id=source.id,
                    source_field=value.field,
                    period_type=period.period_type,
                    period_end=period.end,
                    source_url=page.url,
                    retrieved_at=page.retrieved_at,
                    raw={
                        "field": value.field,
                        "value": str(value.value),
                        "fiscal_year": value.fiscal_year,
                        "fiscal_period": value.fiscal_period,
                    },
                    **fields,
                )
            )
            summary.inserted += 1
            continue
        changed = any(getattr(observation, name) != new for name, new in fields.items())
        for name, new in fields.items():
            setattr(observation, name, new)
        observation.retrieved_at = page.retrieved_at
        observation.source_url = page.url
        if changed:
            summary.updated += 1
        else:
            summary.unchanged += 1
    session.flush()
    logger.info(
        "external observations refreshed",
        extra={"source": source.code, "symbol": company.symbol, "actor": actor},
    )
    return summary


def stored_observations(
    session: Session,
    company_id: uuid.UUID,
    *,
    source_code: str | None = None,
    concept: str | None = None,
    limit: int = 500,
) -> list[tuple[ExternalObservation, Source]]:
    statement = (
        select(ExternalObservation, Source)
        .join(Source, Source.id == ExternalObservation.source_id)
        .where(ExternalObservation.company_id == company_id)
    )
    if source_code is not None:
        statement = statement.where(Source.code == source_code)
    if concept is not None:
        statement = statement.where(ExternalObservation.concept == concept)
    rows = session.execute(
        statement.order_by(
            ExternalObservation.period_end.desc(), Source.code, ExternalObservation.source_field
        ).limit(limit)
    ).all()
    return [(observation, source) for observation, source in rows]


# --- comparison ---------------------------------------------------------------


@dataclass(frozen=True)
class ExternalCheck:
    source: str
    attribution: str | None
    label: str
    fiscal_label: str
    value: Decimal
    precision: Decimal
    status: CheckStatus
    difference: Decimal
    """Our value minus the source's."""
    note: str | None
    retrieved_at: datetime
    source_url: str
    source_scope: StatementScope | None = None
    """The scope the source reports (stated, or evident from agreeing values); ``None``
    when it is not known."""


class Comparable(Protocol):
    """What a candidate fact and a verified fact share for comparison."""

    @property
    def id(self) -> uuid.UUID: ...
    @property
    def concept(self) -> str | None: ...
    @property
    def statement_scope(self) -> StatementScope | None: ...
    @property
    def period_type(self) -> PeriodType | None: ...
    @property
    def period_start(self) -> date | None: ...
    @property
    def period_end(self) -> date | None: ...
    @property
    def normalized_value(self) -> Decimal | None: ...
    @property
    def original_value(self) -> str: ...
    @property
    def original_scale(self) -> Decimal | None: ...


# Our concept -> the source concepts that report the same amount.
_EQUIVALENT = {
    "eps_basic_and_diluted": ("eps_basic", "eps_diluted"),
    "eps_basic": ("eps_basic",),
    "eps_diluted": ("eps_diluted",),
}
_DECIMALS = re.compile(r"\.(\d+)")

_PeriodKey = tuple[str, PeriodType, date | None, date]


def reported_precision(original_value: str, scale: Decimal | None) -> Decimal:
    """The rounding unit of a printed figure: "613,298,162" in thousands is 1,000."""
    match = _DECIMALS.search(original_value)
    return (scale or Decimal(1)) / Decimal(10) ** len(match.group(1) if match else "")


def _agrees(ours: Decimal, our_precision: Decimal, observation: ExternalObservation) -> bool:
    return abs(ours - observation.value) <= (our_precision + observation.precision) / 2


MIN_SCOPE_EVIDENCE = 3
"""Agreeing values needed before a source's scope for a company is inferred."""


def _our_concepts(observation_concept: str) -> set[str]:
    """Our concepts an observation's concept can be compared with."""
    return {observation_concept} | {
        ours for ours, theirs in _EQUIVALENT.items() if observation_concept in theirs
    }


def _source_scopes(
    observations: list[tuple[ExternalObservation, Source]], known: "_Known"
) -> dict[str, StatementScope]:
    """The scope each source reports for this company, where the evidence is clear.

    Vendors rarely say whether figures are consolidated. A source is taken to
    report one scope when at least ``MIN_SCOPE_EVIDENCE`` of its figures agree
    with our values in that scope and more agree with it than with the other.
    """
    tally: dict[str, dict[StatementScope, int]] = {}
    for observation, source in observations:
        if observation.concept is None:
            continue
        for concept in _our_concepts(observation.concept):
            key = (
                concept,
                observation.period_type,
                observation.period_start,
                observation.period_end,
            )
            for scope, value, precision in known.get(key, []):
                if scope is not None and _agrees(value, precision, observation):
                    counts = tally.setdefault(source.code, {})
                    counts[scope] = counts.get(scope, 0) + 1
    scopes: dict[str, StatementScope] = {}
    for code, counts in tally.items():
        ranked = sorted(counts.items(), key=lambda item: item[1], reverse=True)
        best, runner_up = ranked[0], ranked[1] if len(ranked) > 1 else (None, 0)
        if best[1] >= MIN_SCOPE_EVIDENCE and best[1] > runner_up[1]:
            scopes[code] = best[0]
    return scopes


def external_checks(
    session: Session, company_id: uuid.UUID, items: Iterable[Comparable]
) -> dict[uuid.UUID, list[ExternalCheck]]:
    """Every third-party figure for each item's concept and period, compared with it.

    A source whose scope for the company is known (stated, or inferred by
    ``_source_scopes``) is compared only with items in that scope. Two
    queries for any number of items: the company's observations, and the
    values it already has in both scopes.
    """
    items = list(items)
    if not items:
        return {}
    observations, known, source_scopes = _mapped_observations(
        session, company_id, {i.concept for i in items if i.concept}
    )

    checks: dict[uuid.UUID, list[ExternalCheck]] = {}
    for item in items:
        if (
            item.normalized_value is None
            or item.concept is None
            or item.period_type is None
            or item.period_end is None
        ):
            continue
        ours = item.normalized_value
        precision = reported_precision(item.original_value, item.original_scale)
        same_period = (item.concept, item.period_type, item.period_start, item.period_end)
        found: list[ExternalCheck] = []
        for concept in (item.concept, *_EQUIVALENT.get(item.concept, ())):
            key = (concept, item.period_type, item.period_start, item.period_end)
            for observation, source in observations.get(key, []):
                scope = observation.statement_scope or source_scopes.get(source.code)
                if scope is not None and scope != item.statement_scope:
                    continue
                if _agrees(ours, precision, observation):
                    status = CheckStatus.AGREES
                elif scope is None and any(
                    _agrees(value, value_precision, observation)
                    for other, value, value_precision in known.get(same_period, [])
                    if other != item.statement_scope
                ):
                    status = CheckStatus.OTHER_SCOPE
                else:
                    status = CheckStatus.DIFFERS
                found.append(
                    ExternalCheck(
                        source=source.code,
                        attribution=source.attribution,
                        label=observation.source_label,
                        fiscal_label=observation.fiscal_label,
                        value=observation.value,
                        precision=observation.precision,
                        status=status,
                        difference=ours - observation.value,
                        note=observation.note,
                        retrieved_at=observation.retrieved_at,
                        source_url=observation.source_url,
                        source_scope=scope,
                    )
                )
        if found:
            checks[item.id] = found
    return checks


_Known = dict[_PeriodKey, list[tuple[StatementScope | None, Decimal, Decimal]]]
_Observed = dict[_PeriodKey, list[tuple[ExternalObservation, Source]]]


def _mapped_observations(
    session: Session, company_id: uuid.UUID, concepts: set[str]
) -> tuple[_Observed, _Known, dict[str, StatementScope]]:
    """The company's mapped observations by concept and period, the values we hold
    for their concepts and ``concepts``, and each source's evident scope."""
    rows = [
        (observation, source)
        for observation, source in session.execute(
            select(ExternalObservation, Source)
            .join(Source, Source.id == ExternalObservation.source_id)
            .where(
                ExternalObservation.company_id == company_id,
                ExternalObservation.concept.is_not(None),
            )
        ).all()
    ]
    observations: _Observed = {}
    for observation, source in rows:
        if observation.concept is None:  # excluded by the query; narrows the type
            continue
        key = (
            observation.concept,
            observation.period_type,
            observation.period_start,
            observation.period_end,
        )
        observations.setdefault(key, []).append((observation, source))
    observed = {c for o, _ in rows if o.concept for c in _our_concepts(o.concept)}
    known = _known_values(session, company_id, observed | concepts)
    return observations, known, _source_scopes(rows, known)


@dataclass(frozen=True)
class FallbackValue:
    """A third-party figure that may stand in for a missing fact."""

    observation: ExternalObservation
    source: Source
    scope_confirmed: bool
    """The source states, or evidently reports, the requested scope."""


def fallback_values(
    session: Session, company_id: uuid.UUID, scope: StatementScope
) -> dict[_PeriodKey, list[FallbackValue]]:
    """Third-party figures by concept and period for one scope, most precise first.

    Figures from a source that reports the other scope are left out. Figures
    whose scope is not evident (no fact of the company to compare them with
    yet) are kept and marked unconfirmed.
    """
    observations, _, source_scopes = _mapped_observations(session, company_id, set())
    found: dict[_PeriodKey, list[FallbackValue]] = {}
    for key, rows in observations.items():
        for observation, source in rows:
            source_scope = observation.statement_scope or source_scopes.get(source.code)
            if source_scope is not None and source_scope != scope:
                continue
            found.setdefault(key, []).append(
                FallbackValue(observation, source, scope_confirmed=source_scope is not None)
            )
    for values in found.values():
        values.sort(key=lambda v: (v.observation.precision, v.source.code))
    return found


def _known_values(session: Session, company_id: uuid.UUID, concepts: set[str]) -> _Known:
    """Values we hold for these concepts in any scope: verified facts and live candidates."""
    known: _Known = {}

    def add(row: Comparable) -> None:
        if (
            row.concept is None
            or row.period_type is None
            or row.period_end is None
            or row.normalized_value is None
        ):
            return
        key = (row.concept, row.period_type, row.period_start, row.period_end)
        precision = reported_precision(row.original_value, row.original_scale)
        known.setdefault(key, []).append((row.statement_scope, row.normalized_value, precision))

    for fact in session.scalars(
        select(FinancialFact).where(
            FinancialFact.company_id == company_id,
            FinancialFact.concept.in_(concepts),
            FinancialFact.validation_status == EvidenceStatus.VERIFIED,
        )
    ):
        add(fact)
    for candidate in session.scalars(
        select(CandidateFact).where(
            CandidateFact.company_id == company_id,
            CandidateFact.concept.in_(concepts),
            CandidateFact.status != CandidateStatus.SUPERSEDED,
        )
    ):
        add(candidate)
    return known


def checks_by_item(
    session: Session, items: list[Comparable], company_id: uuid.UUID | None
) -> dict[uuid.UUID, list[ExternalCheck]]:
    """``external_checks`` for items of one company (empty without items)."""
    return external_checks(session, company_id, items) if items and company_id else {}
