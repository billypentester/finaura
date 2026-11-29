"""Read-only access to the owner's market database (MySQL on Aiven).

Every row there is third-party (Sarmaaya-sourced) data. Finura uses it to find
companies' result announcements and the links to their PSX PDFs (the PDFs
themselves are the evidence), and for dividend history, which stays labelled as
third-party. The connection verifies the server's certificate and hostname, and
each session is read-only on top of the read-only grants.
"""

import logging
import re
import ssl
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import (
    Date,
    DateTime,
    Engine,
    Numeric,
    TextualSelect,
    create_engine,
    event,
    make_url,
    text,
)
from sqlalchemy.engine.interfaces import DBAPIConnection
from sqlalchemy.exc import DBAPIError, SQLAlchemyError
from sqlalchemy.pool import ConnectionPoolEntry

from finura.core.config import Settings
from finura.core.errors import ConfigurationError, UpstreamError

logger = logging.getLogger(__name__)


class MarketDatabaseError(UpstreamError):
    """The market database could not be read. The message is safe to show users."""

    code = "market_database_unavailable"


@dataclass(frozen=True)
class ResultAnnouncement:
    """A company's financial-results announcement on PSX, as the database lists it."""

    reference: str
    """PSX's announcement number, e.g. ``286023``."""
    symbol: str
    title: str
    posted_on: date
    period_end: date | None
    """The period the results are for: the database's value, else the one in the title."""
    pdf_url: str


def report_title(kind: str, period_end: date) -> str:
    """How listings that give no title name a report, e.g. "Annual results for ..."."""
    return f"{kind} results for the period ended {period_end:%B %d, %Y}"


_RESULTS_QUERY = text(
    """
    SELECT a.source_reference, a.announcement_title, a.posting_date, r.period_ended, t.url
    FROM corporate_announcements a
    JOIN stock_funds s ON s.id = a.stock_id
    LEFT JOIN result_announcements r ON r.announcement_id = a.id
    JOIN corporate_announcement_attachments t ON t.announcement_id = a.id
    WHERE s.integration_id = :symbol AND a.type = 'RESULT' AND t.type = 'PDF'
    ORDER BY a.posting_date, a.source_reference, t.url
    """
).columns(posting_date=Date, period_ended=Date)


@dataclass(frozen=True)
class MarketDividend:
    """A cash dividend as the database lists it, before any quality checks."""

    reference: str
    """The database's own row id."""
    symbol: str
    ex_date: date
    face_value: Decimal
    payout_percent: Decimal
    """Of face value."""
    dividend_per_share: Decimal
    source: str
    """The database's own source tag, e.g. ``sarmaaya``."""
    updated_at: datetime
    """When the database last changed the row (its application stores UTC)."""


_DIVIDENDS_QUERY = text(
    """
    SELECT d.id, d.ex_date, d.face_value, d.payout_percentage, d.dividend_per_share,
           d.source, d.updated_at
    FROM dividend_events d
    JOIN stock_funds s ON s.id = d.stock_id
    WHERE s.integration_id = :symbol AND d.payout_type = 'dividend'
    ORDER BY d.ex_date, d.id
    """
).columns(
    ex_date=Date,
    face_value=Numeric(asdecimal=True),
    payout_percentage=Numeric(asdecimal=True),
    dividend_per_share=Numeric(asdecimal=True),
    updated_at=DateTime,
)

_MONTHS = {
    name: number
    for number, names in enumerate(
        (
            ("january", "jan"),
            ("february", "feb"),
            ("march", "mar"),
            ("april", "apr"),
            ("may",),
            ("june", "jun"),
            ("july", "jul"),
            ("august", "aug"),
            ("september", "sep", "sept"),
            ("october", "oct"),
            ("november", "nov"),
            ("december", "dec"),
        ),
        start=1,
    )
    for name in names
}
_MONTH = "(" + "|".join(sorted(_MONTHS, key=len, reverse=True)) + ")"
_DATE_PATTERNS = (
    # "September 30, 2026", "March 31. 2026", "MARCH 31 2026"
    (re.compile(rf"\b{_MONTH}\s+(\d{{1,2}})[,.]?\s+(\d{{4}})\b", re.I), ("m", "d", "y")),
    # "30 Sep 2026", "31 December 2025"
    (re.compile(rf"\b(\d{{1,2}})\s+{_MONTH}[,.]?\s+(\d{{4}})\b", re.I), ("d", "m", "y")),
    # "30-06-2026"
    (re.compile(r"\b(\d{1,2})-(\d{1,2})-(\d{4})\b"), ("d", "m", "y")),
)


def period_end_from_title(title: str) -> date | None:
    """The date in a result announcement's title ("... Ended September 30, 2026")."""
    for pattern, order in _DATE_PATTERNS:
        match = pattern.search(title)
        if match is None:
            continue
        parts = dict(zip(order, match.groups(), strict=True))
        month = _MONTHS.get(parts["m"].lower()) or int(parts["m"])
        try:
            return date(int(parts["y"]), month, int(parts["d"]))
        except ValueError:
            return None
    return None


def _rows(engine: Engine, query: TextualSelect, symbol: str) -> list[tuple[Any, ...]]:
    try:
        with engine.connect() as connection:
            return [tuple(row) for row in connection.execute(query, {"symbol": symbol})]
    except SQLAlchemyError as exc:
        cause = exc.orig if isinstance(exc, DBAPIError) else exc
        logger.warning("market database query failed", extra={"error": str(cause)})
        raise MarketDatabaseError("the market database could not be read") from exc


def result_announcements(engine: Engine, symbol: str) -> list[ResultAnnouncement]:
    """Every financial-results announcement of a company that links a PDF."""
    return [
        ResultAnnouncement(
            reference=str(reference) if reference is not None else url,
            symbol=symbol,
            title=title,
            posted_on=posted_on,
            period_end=period_ended or period_end_from_title(title),
            pdf_url=url,
        )
        for reference, title, posted_on, period_ended, url in _rows(engine, _RESULTS_QUERY, symbol)
    ]


def dividend_events(engine: Engine, symbol: str) -> list[MarketDividend]:
    """Every cash dividend the database lists for a company, oldest ex-date first."""
    return [
        MarketDividend(
            reference=str(reference),
            symbol=symbol,
            ex_date=ex_date,
            face_value=face_value,
            payout_percent=payout_percent,
            dividend_per_share=dividend_per_share,
            source=source,
            updated_at=updated_at.replace(tzinfo=UTC),
        )
        for (
            reference,
            ex_date,
            face_value,
            payout_percent,
            dividend_per_share,
            source,
            updated_at,
        ) in _rows(engine, _DIVIDENDS_QUERY, symbol)
    ]


def _read_only(connection: DBAPIConnection, _: ConnectionPoolEntry) -> None:
    cursor = connection.cursor()
    try:
        cursor.execute("SET SESSION TRANSACTION READ ONLY")
    finally:
        cursor.close()


def create_market_engine(url: str, ca_file: Path, *, timeout_seconds: int) -> Engine:
    """An engine for the market database over verified TLS, read-only per session."""
    parsed = make_url(url)
    if parsed.drivername not in ("mysql", "mysql+pymysql"):
        raise MarketDatabaseError("the market database URL must be a mysql:// URL")
    parsed = parsed.set(drivername="mysql+pymysql")
    tls = ssl.create_default_context(cafile=str(ca_file))  # verifies chain and hostname
    engine = create_engine(
        parsed,
        connect_args={
            "ssl": tls,
            "connect_timeout": timeout_seconds,
            "read_timeout": timeout_seconds,
        },
        pool_pre_ping=True,
    )
    event.listen(engine, "connect", _read_only)
    return engine


@contextmanager
def market_engine(settings: Settings) -> Iterator[Engine]:
    try:
        url, ca_file = settings.validated_market_database()
    except ConfigurationError as exc:
        raise MarketDatabaseError(f"the market database is not configured: {exc.message}") from exc
    engine = create_market_engine(
        url, ca_file, timeout_seconds=settings.market_database_timeout_seconds
    )
    try:
        yield engine
    finally:
        engine.dispose()


def company_result_announcements(settings: Settings, symbol: str) -> list[ResultAnnouncement]:
    """A company's results announcements, read from the configured market database."""
    with market_engine(settings) as engine:
        return result_announcements(engine, symbol)


def company_dividend_events(settings: Settings, symbol: str) -> list[MarketDividend]:
    """A company's cash dividends, read from the configured market database."""
    with market_engine(settings) as engine:
        return dividend_events(engine, symbol)
