"""Reading result announcements and dividends from the market database (an in-memory
SQLite copy of its tables; the rows are synthetic)."""

from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import Engine, create_engine, text

from finura.reports.market_database import (
    MarketDatabaseError,
    create_market_engine,
    dividend_events,
    period_end_from_title,
    result_announcements,
)

SCHEMA = (
    "CREATE TABLE stock_funds (id TEXT PRIMARY KEY, integration_id TEXT NOT NULL)",
    "CREATE TABLE corporate_announcements (id TEXT PRIMARY KEY, stock_id TEXT NOT NULL, "
    "type TEXT NOT NULL, announcement_title TEXT NOT NULL, posting_date DATE NOT NULL, "
    "source_reference TEXT)",
    "CREATE TABLE result_announcements (id TEXT PRIMARY KEY, announcement_id TEXT NOT NULL, "
    "period_ended DATE)",
    "CREATE TABLE corporate_announcement_attachments (id TEXT PRIMARY KEY, "
    "announcement_id TEXT NOT NULL, url TEXT NOT NULL, type TEXT NOT NULL)",
    "CREATE TABLE dividend_events (id TEXT PRIMARY KEY, stock_id TEXT NOT NULL, "
    "ex_date DATE NOT NULL, face_value NUMERIC NOT NULL, payout_percentage NUMERIC NOT NULL, "
    "dividend_per_share NUMERIC NOT NULL, payout_type TEXT NOT NULL, source TEXT NOT NULL, "
    "created_at DATETIME NOT NULL, updated_at DATETIME NOT NULL)",
)
PDF = "https://dps.psx.com.pk/download/document/{}.pdf"


@pytest.fixture
def market() -> Engine:
    engine = create_engine("sqlite://")
    rows = [
        "INSERT INTO stock_funds VALUES ('s1', 'SYNTH'), ('s2', 'OTHER')",
        # A quarter with its period stored.
        "INSERT INTO corporate_announcements VALUES "
        "('a1', 's1', 'RESULT', 'Financial Results for the Quarter Ended 31 March 2026', "
        "'2026-04-29', '100001')",
        "INSERT INTO result_announcements VALUES ('r1', 'a1', '2026-03-31')",
        "INSERT INTO dividend_events VALUES "
        "('d2', 's1', '2026-08-10', 10, 145, '14.5', 'dividend', 'sarmaaya', "
        "'2026-09-19 12:46:50', '2026-09-19 12:46:50'), "
        "('d1', 's1', '2015-01-01', 10, 118.6, '11.86', 'dividend', 'sarmaaya', "
        "'2026-09-19 13:57:15', '2026-09-19 13:57:15'), "
        # Not a cash dividend, or not this company: never listed.
        "('d3', 's1', '2026-09-01', 10, 10, '1', 'bonus', 'sarmaaya', "
        "'2026-09-19 12:00:00', '2026-09-19 12:00:00'), "
        "('d4', 's2', '2026-08-10', 10, 50, '5', 'dividend', 'sarmaaya', "
        "'2026-09-19 12:00:00', '2026-09-19 12:00:00')",
        # A result without a stored period (read from its title) or result row.
        "INSERT INTO corporate_announcements VALUES "
        "('a2', 's1', 'RESULT', 'Financial Results for the Quarter Ended on September 30, "
        "2026', '2026-10-29', '100002')",
        # Not results, or not this company: never listed.
        "INSERT INTO corporate_announcements VALUES "
        "('a3', 's1', 'BOARD_MEETING', 'Board Meeting', '2026-04-07', '100003'), "
        "('a4', 's2', 'RESULT', 'Financial Results', '2026-04-20', '100004')",
    ]
    attachments = [
        {"id": "t1", "announcement": "a1", "url": PDF.format(100001), "type": "PDF"},
        {
            "id": "t2",
            "announcement": "a1",
            "url": "https://dps.psx.com.pk/download/image/100001-1.gif",
            "type": "IMAGE",
        },
        {"id": "t3", "announcement": "a2", "url": PDF.format(100002), "type": "PDF"},
        {"id": "t4", "announcement": "a3", "url": PDF.format(100003), "type": "PDF"},
        {"id": "t5", "announcement": "a4", "url": PDF.format(100004), "type": "PDF"},
    ]
    with engine.begin() as connection:
        for statement in (*SCHEMA, *rows):
            connection.execute(text(statement))
        connection.execute(
            text(
                "INSERT INTO corporate_announcement_attachments "
                "VALUES (:id, :announcement, :url, :type)"
            ),
            attachments,
        )
    return engine


def test_lists_a_companys_result_pdfs_oldest_first(market: Engine) -> None:
    found = result_announcements(market, "SYNTH")
    assert [(a.reference, a.posted_on, a.period_end, a.pdf_url) for a in found] == [
        ("100001", date(2026, 4, 29), date(2026, 3, 31), PDF.format(100001)),
        ("100002", date(2026, 10, 29), date(2026, 9, 30), PDF.format(100002)),
    ]
    assert found[0].symbol == "SYNTH"
    assert result_announcements(market, "NONE") == []


def test_lists_a_companys_cash_dividends_oldest_first(market: Engine) -> None:
    found = dividend_events(market, "SYNTH")
    assert [(d.reference, d.ex_date, d.dividend_per_share, d.payout_percent) for d in found] == [
        ("d1", date(2015, 1, 1), Decimal("11.86"), Decimal("118.6")),
        ("d2", date(2026, 8, 10), Decimal("14.5"), Decimal("145")),
    ]
    assert (found[1].face_value, found[1].source, found[1].symbol) == (
        Decimal("10"),
        "sarmaaya",
        "SYNTH",
    )
    assert found[1].updated_at == datetime(2026, 9, 19, 12, 46, 50, tzinfo=UTC)
    assert dividend_events(market, "NONE") == []


def test_a_failing_database_raises_a_safe_error() -> None:
    engine = create_engine("sqlite://")  # no tables
    with pytest.raises(MarketDatabaseError, match="could not be read") as raised:
        result_announcements(engine, "SYNTH")
    assert "no such table" not in raised.value.message
    with pytest.raises(MarketDatabaseError, match="could not be read"):
        dividend_events(engine, "SYNTH")


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Financial Results for the Quarter Ended March 31. 2026", date(2026, 3, 31)),
        ("Financial Results for the Quarter Ended 30 Jun 2026", date(2026, 6, 30)),
        ("FINANCIAL RESULTS FOR THE PERIOD ENDED MARCH 31 2026", date(2026, 3, 31)),
        ("Financial Results for the Year Ended 30-06-2026", date(2026, 6, 30)),
        ("Financial Results for the Year Ended December 31, 2025", date(2025, 12, 31)),
        ("Financial Results for the Quarter Ended 31 December 2025", date(2025, 12, 31)),
        ("Financial Results", None),
        ("Financial Results for the Quarter Ended 31 June 2026", None),  # no such date
    ],
)
def test_period_end_from_title(title: str, expected: date | None) -> None:
    assert period_end_from_title(title) == expected


def test_only_mysql_urls_are_accepted(tmp_path: Path) -> None:
    ca = tmp_path / "ca.pem"
    with pytest.raises(MarketDatabaseError, match="mysql://"):
        create_market_engine("postgresql://user:pass@host/db", ca, timeout_seconds=5)
