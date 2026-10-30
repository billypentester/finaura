"""Fetching and storing daily market prices."""

import logging
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from finura.companies.service import get_company_by_symbol
from finura.core.config import Settings
from finura.core.errors import NotFoundError, PermissionDeniedError
from finura.market.models import MarketPrice
from finura.sources import sarmaaya
from finura.sources.models import AccessPolicy, Source

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Revision:
    trade_date: date
    stored: Decimal
    reported: Decimal


@dataclass
class RefreshResult:
    symbol: str
    source_url: str
    retrieved_at: datetime
    received: int = 0
    inserted: int = 0
    updated_provisional: int = 0
    unchanged: int = 0
    revisions: list[Revision] = field(default_factory=list)


def price_source(session: Session) -> Source:
    source = session.scalar(select(Source).where(Source.code == sarmaaya.SOURCE_CODE))
    if source is None:
        raise NotFoundError("price source is not registered; run `finura.cli seed`")
    if source.access_policy is not AccessPolicy.PERMITTED:
        raise PermissionDeniedError(
            f"source '{source.code}' may not be used: policy is {source.access_policy.value}"
        )
    return source


def fetch(
    symbol: str, days: int, settings: Settings, transport: httpx.BaseTransport | None = None
) -> sarmaaya.PriceHistory:
    return sarmaaya.fetch_price_history(
        symbol,
        days,
        base_url=settings.sarmaaya_base_url,
        timeout_seconds=settings.market_data_timeout_seconds,
        retries=settings.market_data_retries,
        transport=transport,
    )


def refresh_prices(
    session: Session,
    symbol: str,
    days: int,
    *,
    settings: Settings,
    actor: str,
    transport: httpx.BaseTransport | None = None,
) -> RefreshResult:
    """Fetch ``days`` of prices for a registered company and store them."""
    company = get_company_by_symbol(session, symbol)
    source = price_source(session)
    history = fetch(company.symbol, days, settings, transport)
    today = sarmaaya.psx_today(history.retrieved_at)
    result = RefreshResult(
        symbol=company.symbol,
        source_url=history.url,
        retrieved_at=history.retrieved_at,
        received=len(history.rows),
    )
    stored = {
        p.trade_date: p
        for p in session.scalars(
            select(MarketPrice)
            .where(
                MarketPrice.company_id == company.id,
                MarketPrice.source_id == source.id,
                MarketPrice.trade_date.in_([row.trade_date for row in history.rows]),
            )
            .with_for_update()
        )
    }
    for row in history.rows:
        final = row.trade_date < today
        existing = stored.get(row.trade_date)
        if existing is None:
            session.add(
                MarketPrice(
                    company_id=company.id,
                    source_id=source.id,
                    trade_date=row.trade_date,
                    price=row.price,
                    currency="PKR",
                    volume=row.volume,
                    market_cap=row.market_cap,
                    is_final=final,
                    retrieved_at=history.retrieved_at,
                    source_url=history.url,
                    raw=row.raw,
                )
            )
            result.inserted += 1
        elif not existing.is_final:
            existing.price = row.price
            existing.volume = row.volume
            existing.market_cap = row.market_cap
            existing.is_final = final
            existing.retrieved_at = history.retrieved_at
            existing.source_url = history.url
            existing.raw = row.raw
            result.updated_provisional += 1
        elif existing.price != row.price:
            # A final price is evidence already used; never overwrite it silently.
            result.revisions.append(Revision(row.trade_date, existing.price, row.price))
        else:
            result.unchanged += 1
    session.flush()
    logger.info(
        "prices refreshed",
        extra={
            "symbol": company.symbol,
            "actor": actor,
            "inserted": result.inserted,
            "updated": result.updated_provisional,
            "revisions": len(result.revisions),
        },
    )
    return result


def stored_prices(session: Session, company_id: uuid.UUID, limit: int) -> list[MarketPrice]:
    return list(
        session.scalars(
            select(MarketPrice)
            .where(MarketPrice.company_id == company_id)
            .order_by(MarketPrice.trade_date.desc())
            .limit(limit)
        ).all()
    )


def latest_final_price(session: Session, company_id: uuid.UUID) -> MarketPrice | None:
    """The most recent completed trading day's price; never an intraday one."""
    return session.scalar(
        select(MarketPrice)
        .where(MarketPrice.company_id == company_id, MarketPrice.is_final.is_(True))
        .order_by(MarketPrice.trade_date.desc())
        .limit(1)
    )
