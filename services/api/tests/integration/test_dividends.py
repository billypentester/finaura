"""Dividend storage from a STUBBED market database (no live connection)."""

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from finura.api.v1 import dividends as dividends_api
from finura.core.config import Settings
from finura.core.errors import NotFoundError, PermissionDeniedError
from finura.dividends import service
from finura.dividends.models import DividendEvent
from finura.dividends.quality import DividendIssue
from finura.reports.market_database import MarketDividend
from finura.sources.models import AccessPolicy, Source

pytestmark = pytest.mark.integration

RETRIEVED = datetime(2026, 11, 15, 10, 0, tzinfo=UTC)


def _dividend(reference: str, ex_date: date, dps: str, payout: str | None = None) -> MarketDividend:
    return MarketDividend(
        reference=reference,
        symbol="FFC",
        ex_date=ex_date,
        face_value=Decimal("10"),
        payout_percent=Decimal(payout) if payout else Decimal(dps) * 10,
        dividend_per_share=Decimal(dps),
        source="sarmaaya",
        updated_at=datetime(2026, 9, 19, 12, 0, tzinfo=UTC),
    )


HISTORY = [
    _dividend("d1", date(2019, 1, 1), "10.8"),
    _dividend("d2", date(2020, 12, 3), "2.55"),
    _dividend("d3", date(2020, 12, 7), "2.55"),
    _dividend("d4", date(2026, 8, 10), "14.5"),
]


def _refresh(
    session: Session, reported: list[MarketDividend], symbol: str = "FFC"
) -> service.RefreshResult:
    return service.refresh_dividends(
        session, symbol, reported, retrieved_at=RETRIEVED, actor="test"
    )


def _stored(session: Session) -> dict[str, DividendEvent]:
    session.expire_all()
    return {d.source_reference: d for d in session.scalars(select(DividendEvent))}


def test_dividends_are_stored_as_reported_with_provenance(seeded_session: Session) -> None:
    result = _refresh(seeded_session, HISTORY)
    assert (result.received, result.inserted, result.unchanged) == (4, 4, 0)

    stored = _stored(seeded_session)
    assert stored["d1"].ex_date == date(2019, 1, 1)  # the placeholder is kept as reported
    assert stored["d4"].dividend_per_share == Decimal("14.5")
    assert stored["d4"].currency == "PKR"
    assert stored["d4"].retrieved_at == RETRIEVED
    assert stored["d4"].raw["source"] == "sarmaaya"


def test_issues_are_worked_out_when_read(seeded_session: Session) -> None:
    _refresh(seeded_session, HISTORY)
    company_id = _stored(seeded_session)["d1"].company_id
    source = service.dividend_source(seeded_session)

    listed = service.stored_dividends(seeded_session, company_id, source.id)
    assert [(d.event.source_reference, d.issues) for d in listed] == [
        ("d4", ()),
        ("d3", (DividendIssue.POSSIBLE_DUPLICATE,)),
        ("d2", ()),
        ("d1", (DividendIssue.YEAR_ONLY_DATE,)),
    ]


def test_a_stored_dividend_is_never_overwritten(seeded_session: Session) -> None:
    _refresh(seeded_session, HISTORY)
    changed = [*HISTORY[:3], _dividend("d4", date(2026, 8, 10), "15")]
    result = _refresh(seeded_session, changed)

    assert result.unchanged == 3
    assert [(r.reference, r.stored, r.reported) for r in result.revisions] == [
        ("d4", Decimal("14.5"), Decimal("15"))
    ]
    assert _stored(seeded_session)["d4"].dividend_per_share == Decimal("14.5")


def test_dividends_the_source_drops_are_kept_and_counted(seeded_session: Session) -> None:
    _refresh(seeded_session, HISTORY)
    result = _refresh(seeded_session, HISTORY[1:])
    assert result.no_longer_listed == 1
    assert "d1" in _stored(seeded_session)


def test_only_registered_companies_are_stored(seeded_session: Session) -> None:
    with pytest.raises(NotFoundError):
        _refresh(seeded_session, HISTORY, symbol="LUCK")


def test_a_restricted_source_is_not_used(seeded_session: Session) -> None:
    registered = seeded_session.scalar(select(Source).where(Source.code == service.SOURCE_CODE))
    assert registered is not None
    registered.access_policy = AccessPolicy.RESTRICTED
    seeded_session.flush()
    with pytest.raises(PermissionDeniedError):
        _refresh(seeded_session, HISTORY)


def test_dividends_api(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    def from_database(settings: Settings, symbol: str) -> list[MarketDividend]:
        assert symbol == "FFC"
        return HISTORY

    monkeypatch.setattr(dividends_api, "company_dividend_events", from_database)
    url = "/api/v1/companies/ffc/dividends"

    refreshed = client.post(f"{url}/refresh")
    assert refreshed.status_code == 200
    assert (refreshed.json()["inserted"], refreshed.json()["revisions"]) == (4, [])

    listed = client.get(url).json()
    assert (listed["symbol"], listed["source"], listed["third_party"]) == (
        "FFC",
        service.SOURCE_CODE,
        True,
    )
    assert "Sarmaaya" in listed["attribution"]
    newest, *_, placeholder = listed["items"]
    assert (newest["ex_date"], newest["dividend_per_share"], newest["issues"]) == (
        "2026-08-10",
        "14.5",
        [],
    )
    assert (placeholder["ex_date"], placeholder["year"], placeholder["issues"]) == (
        None,
        2019,
        ["year_only_date"],
    )


def test_dividends_api_without_a_market_database_says_so(client: TestClient) -> None:
    response = client.post("/api/v1/companies/FFC/dividends/refresh")
    assert response.status_code == 502
    assert response.json()["error"]["code"] == "market_database_unavailable"
