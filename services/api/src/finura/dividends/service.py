"""Storing third-party dividend history and reading it with its quality checks."""

import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from finura.companies.service import get_company_by_symbol
from finura.core.errors import NotFoundError, PermissionDeniedError
from finura.dividends.models import DividendEvent
from finura.dividends.quality import DividendIssue, assess
from finura.reports.market_database import MarketDividend
from finura.sources.models import AccessPolicy, Source

logger = logging.getLogger(__name__)

SOURCE_CODE = "owner_market_database"
CURRENCY = "PKR"
"""PSX dividends are paid in rupees; the source does not state a currency."""


@dataclass(frozen=True)
class Revision:
    reference: str
    ex_date: date
    stored: Decimal
    reported: Decimal


@dataclass
class RefreshResult:
    symbol: str
    retrieved_at: datetime
    received: int = 0
    inserted: int = 0
    unchanged: int = 0
    revisions: list[Revision] = field(default_factory=list)
    """Stored events the source now reports differently; not applied."""
    no_longer_listed: int = 0
    """Stored events the source no longer lists; kept."""


@dataclass(frozen=True)
class AssessedDividend:
    event: DividendEvent
    issues: tuple[DividendIssue, ...]


def dividend_source(session: Session) -> Source:
    source = session.scalar(select(Source).where(Source.code == SOURCE_CODE))
    if source is None:
        raise NotFoundError("dividend source is not registered; run `finura.cli seed`")
    if source.access_policy is not AccessPolicy.PERMITTED:
        raise PermissionDeniedError(
            f"source '{source.code}' may not be used: policy is {source.access_policy.value}"
        )
    return source


def _differs(event: DividendEvent, reported: MarketDividend) -> bool:
    return (event.ex_date, event.dividend_per_share, event.face_value, event.payout_percent) != (
        reported.ex_date,
        reported.dividend_per_share,
        reported.face_value,
        reported.payout_percent,
    )


def refresh_dividends(
    session: Session,
    symbol: str,
    reported: Sequence[MarketDividend],
    *,
    retrieved_at: datetime,
    actor: str,
) -> RefreshResult:
    """Store a registered company's dividends as the source reports them."""
    company = get_company_by_symbol(session, symbol)
    source = dividend_source(session)
    result = RefreshResult(symbol=company.symbol, retrieved_at=retrieved_at, received=len(reported))
    stored = {
        event.source_reference: event
        for event in session.scalars(
            select(DividendEvent)
            .where(DividendEvent.company_id == company.id, DividendEvent.source_id == source.id)
            .with_for_update()
        )
    }
    for dividend in reported:
        existing = stored.get(dividend.reference)
        if existing is None:
            session.add(
                DividendEvent(
                    company_id=company.id,
                    source_id=source.id,
                    source_reference=dividend.reference,
                    ex_date=dividend.ex_date,
                    dividend_per_share=dividend.dividend_per_share,
                    face_value=dividend.face_value,
                    payout_percent=dividend.payout_percent,
                    currency=CURRENCY,
                    source_updated_at=dividend.updated_at,
                    retrieved_at=retrieved_at,
                    raw={
                        "id": dividend.reference,
                        "ex_date": dividend.ex_date.isoformat(),
                        "face_value": str(dividend.face_value),
                        "payout_percentage": str(dividend.payout_percent),
                        "dividend_per_share": str(dividend.dividend_per_share),
                        "source": dividend.source,
                        "updated_at": dividend.updated_at.isoformat(),
                    },
                )
            )
            result.inserted += 1
        elif _differs(existing, dividend):
            # Shown and possibly used already; never overwrite it silently.
            result.revisions.append(
                Revision(
                    dividend.reference,
                    existing.ex_date,
                    existing.dividend_per_share,
                    dividend.dividend_per_share,
                )
            )
        else:
            result.unchanged += 1
    result.no_longer_listed = len(stored.keys() - {d.reference for d in reported})
    session.flush()
    logger.info(
        "dividends refreshed",
        extra={
            "symbol": company.symbol,
            "actor": actor,
            "inserted": result.inserted,
            "revisions": len(result.revisions),
            "no_longer_listed": result.no_longer_listed,
        },
    )
    return result


def stored_dividends(
    session: Session, company_id: uuid.UUID, source_id: uuid.UUID
) -> list[AssessedDividend]:
    """A company's dividends from one source, newest ex-date first, each with its issues."""
    events = list(
        session.scalars(
            select(DividendEvent)
            .where(DividendEvent.company_id == company_id, DividendEvent.source_id == source_id)
            .order_by(DividendEvent.ex_date.desc(), DividendEvent.source_reference)
        )
    )
    return [
        AssessedDividend(event, issues)
        for event, issues in zip(events, assess(events), strict=True)
    ]
