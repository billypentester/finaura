"""Price storage with a MOCKED price source (no live calls)."""

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from finura.core.config import Settings
from finura.core.errors import NotFoundError, PermissionDeniedError
from finura.market import service
from finura.market.models import MarketPrice
from finura.sources import sarmaaya
from finura.sources.models import AccessPolicy, Source
from tests.conftest import auth

pytestmark = pytest.mark.integration

TODAY = sarmaaya.psx_today(datetime.now(UTC))
YESTERDAY = TODAY - timedelta(days=1)


def _body(prices: dict[object, str]) -> bytes:
    rows = ", ".join(
        f'{{"symbol": "FFC", "price": {price}, "date": "{day}T00:00:00.000Z", '
        f'"volume": 100, "marketCap": 1000}}'
        for day, price in prices.items()
    )
    return f'{{"success": true, "message": "Success", "response": [{rows}]}}'.encode()


class FakeSource:
    """Serves whatever prices the test sets."""

    def __init__(self) -> None:
        self.prices: dict[object, str] = {}

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(lambda _: httpx.Response(200, content=_body(self.prices)))


@pytest.fixture
def source() -> FakeSource:
    return FakeSource()


def _refresh(
    session: Session, settings: Settings, source: FakeSource, symbol: str = "FFC"
) -> service.RefreshResult:
    return service.refresh_prices(
        session, symbol, 7, settings=settings, actor="test", transport=source.transport()
    )


def _stored(session: Session) -> dict[object, MarketPrice]:
    session.expire_all()
    return {p.trade_date: p for p in session.scalars(select(MarketPrice))}


def test_prices_are_stored_with_provenance_and_today_is_not_final(
    seeded_session: Session, test_settings: Settings, source: FakeSource
) -> None:
    source.prices = {TODAY: "563", YESTERDAY: "561.05"}
    result = _refresh(seeded_session, test_settings, source)
    assert (result.received, result.inserted) == (2, 2)

    stored = _stored(seeded_session)
    assert stored[YESTERDAY].price == Decimal("561.05")
    assert stored[YESTERDAY].is_final
    assert not stored[TODAY].is_final  # may be intraday
    assert stored[TODAY].source_url.endswith("/api/stocks/price-history/FFC?days=7")
    assert stored[TODAY].currency == "PKR"

    latest = service.latest_final_price(seeded_session, stored[TODAY].company_id)
    assert latest is not None
    assert latest.trade_date == YESTERDAY  # never the intraday row


def test_provisional_prices_are_updated_and_final_ones_never_overwritten(
    seeded_session: Session, test_settings: Settings, source: FakeSource
) -> None:
    source.prices = {TODAY: "563", YESTERDAY: "561.05"}
    _refresh(seeded_session, test_settings, source)

    source.prices = {TODAY: "565.5", YESTERDAY: "560.00"}
    result = _refresh(seeded_session, test_settings, source)

    assert result.updated_provisional == 1
    assert [(r.trade_date, r.stored, r.reported) for r in result.revisions] == [
        (YESTERDAY, Decimal("561.05"), Decimal("560.00"))
    ]
    stored = _stored(seeded_session)
    assert stored[TODAY].price == Decimal("565.5")
    assert stored[YESTERDAY].price == Decimal("561.05")


def test_unchanged_final_prices_are_counted(
    seeded_session: Session, test_settings: Settings, source: FakeSource
) -> None:
    source.prices = {YESTERDAY: "561.05"}
    _refresh(seeded_session, test_settings, source)
    assert _refresh(seeded_session, test_settings, source).unchanged == 1


def test_only_registered_companies_are_stored(
    seeded_session: Session, test_settings: Settings, source: FakeSource
) -> None:
    with pytest.raises(NotFoundError):
        _refresh(seeded_session, test_settings, source, symbol="LUCK")


def test_a_restricted_source_is_not_used(
    seeded_session: Session, test_settings: Settings, source: FakeSource
) -> None:
    registered = seeded_session.scalar(select(Source).where(Source.code == sarmaaya.SOURCE_CODE))
    assert registered is not None
    registered.access_policy = AccessPolicy.RESTRICTED
    seeded_session.flush()
    with pytest.raises(PermissionDeniedError):
        _refresh(seeded_session, test_settings, source)


@pytest.fixture
def mocked_fetch(source: FakeSource, monkeypatch: pytest.MonkeyPatch) -> FakeSource:
    real = service.fetch

    def fetch(symbol: str, days: int, settings: Settings, transport: object = None) -> object:
        return real(symbol, days, settings, source.transport())

    monkeypatch.setattr(service, "fetch", fetch)
    return source


def test_prices_api(client: TestClient, mocked_fetch: FakeSource) -> None:
    mocked_fetch.prices = {TODAY: "563", YESTERDAY: "561.05"}
    url = "/api/v1/companies/FFC/prices"
    assert client.post(f"{url}/refresh").status_code == 401
    assert client.post(f"{url}/refresh", headers=auth("reviewer")).status_code == 403

    refreshed = client.post(f"{url}/refresh", params={"days": 7}, headers=auth("ingestor"))
    assert refreshed.status_code == 200
    assert refreshed.json()["inserted"] == 2

    listed = client.get(url, headers=auth("reviewer")).json()
    assert listed["source"] == "sarmaaya_price_history"
    assert "Sarmaaya" in listed["attribution"]
    assert [(i["price"], i["is_final"]) for i in listed["items"]] == [
        ("563", False),
        ("561.05", True),
    ]


def test_source_failure_is_a_bad_gateway(
    client: TestClient, source: FakeSource, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("finura.sources.sarmaaya.time.sleep", lambda _: None)

    def failing(symbol: str, days: int, settings: Settings, transport: object = None) -> object:
        return sarmaaya.fetch_price_history(
            symbol,
            days,
            base_url="https://prices.example",
            timeout_seconds=1,
            retries=0,
            transport=httpx.MockTransport(lambda _: httpx.Response(503)),
        )

    monkeypatch.setattr(service, "fetch", failing)
    response = client.post("/api/v1/companies/FFC/prices/refresh", headers=auth("ingestor"))
    assert response.status_code == 502
    assert response.json()["error"]["code"] == "market_data_unavailable"
    assert json.loads(response.content)["error"]["message"].startswith("the price source")
