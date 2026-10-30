"""Sarmaaya adapter against a MOCKED transport (no live calls)."""

import json
from collections.abc import Callable
from decimal import Decimal

import httpx
import pytest

from finura.sources import sarmaaya
from finura.sources.sarmaaya import MarketDataError, fetch_price_history, parse_response

BASE = "https://prices.example"


def payload(*rows: dict[str, object], success: bool = True) -> bytes:
    return json.dumps({"success": success, "message": "Success", "response": list(rows)}).encode()


def row(date: str, price: str | int = "561.05", **extra: object) -> dict[str, object]:
    # Raw JSON numbers, exactly as the source sends them.
    return {
        "symbol": "FFC",
        "price": price,
        "date": f"{date}T00:00:00.000Z",
        "volume": 1916887,
        "marketCap": "807364001145.1",
        **extra,
    }


def raw_json(rows: list[dict[str, object]]) -> bytes:
    body = json.dumps({"success": True, "message": "Success", "response": rows})
    # Turn quoted numeric strings back into JSON numbers to mimic the API.
    for r in rows:
        for key in ("price", "marketCap"):
            value = r.get(key)
            if isinstance(value, str):
                body = body.replace(f'"{key}": "{value}"', f'"{key}": {value}')
    return body.encode()


def test_numbers_are_parsed_exactly() -> None:
    (parsed,) = parse_response(raw_json([row("2026-10-29")]), "FFC")
    assert parsed.price == Decimal("561.05")  # a float would be 561.049999...
    assert parsed.market_cap == Decimal("807364001145.1")
    assert parsed.volume == 1916887
    assert str(parsed.trade_date) == "2026-10-29"


def test_integer_prices_are_accepted() -> None:
    (parsed,) = parse_response(raw_json([row("2026-10-30", 563)]), "FFC")
    assert parsed.price == Decimal(563)


@pytest.mark.parametrize(
    ("body", "message"),
    [
        (b"<html>", "invalid JSON"),
        (payload(success=False), "reported a failure"),
        (json.dumps({"success": True, "response": None}).encode(), "no price list"),
        (raw_json([row("2026-10-29", symbol="EFERT")]), "is not FFC"),
        (raw_json([row("2026-10-29", "0")]), "must be positive"),
        (raw_json([row("2026-10-29", "-1")]), "must be positive"),
        (raw_json([{**row("2026-10-29"), "date": "yesterday"}]), "invalid date"),
        (raw_json([row("2026-10-29"), row("2026-10-29")]), "duplicate date"),
        (payload({**row("2026-10-29"), "price": "n/a"}), "not a number"),
        (raw_json([{**row("2026-10-29"), "volume": -5}]), "invalid volume"),
    ],
)
def test_malformed_responses_fail_as_a_whole(body: bytes, message: str) -> None:
    with pytest.raises(MarketDataError, match=message):
        parse_response(body, "FFC")


@pytest.mark.parametrize("symbol", ["", "FF C", "../etc", "ffc?x=1", "A" * 13])
def test_symbols_are_validated(symbol: str) -> None:
    with pytest.raises(MarketDataError, match="not a valid PSX symbol"):
        sarmaaya.validate_symbol(symbol)


def _transport(handler: Callable[[httpx.Request], httpx.Response]) -> httpx.MockTransport:
    return httpx.MockTransport(handler)


def test_fetch_builds_the_documented_request(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=raw_json([row("2026-10-29")]))

    history = fetch_price_history(
        "ffc", 7, base_url=BASE, timeout_seconds=5, retries=0, transport=_transport(handler)
    )
    assert str(seen[0].url) == f"{BASE}/api/stocks/price-history/FFC?days=7"
    assert history.symbol == "FFC"
    assert history.url.endswith("?days=7")
    assert history.retrieved_at.tzinfo is not None


def test_transient_failures_are_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("finura.sources.sarmaaya.time.sleep", lambda _: None)
    responses = iter(
        [httpx.Response(503), httpx.Response(200, content=raw_json([row("2026-10-29")]))]
    )
    history = fetch_price_history(
        "FFC",
        7,
        base_url=BASE,
        timeout_seconds=5,
        retries=2,
        transport=_transport(lambda _: next(responses)),
    )
    assert len(history.rows) == 1


def test_persistent_failures_give_a_safe_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("finura.sources.sarmaaya.time.sleep", lambda _: None)

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused to 10.0.0.1", request=request)

    with pytest.raises(
        MarketDataError, match="could not be reached \\(after 3 attempts\\)"
    ) as raised:
        fetch_price_history(
            "FFC", 7, base_url=BASE, timeout_seconds=5, retries=2, transport=_transport(handler)
        )
    assert "10.0.0.1" not in raised.value.message


def test_timeouts_are_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("finura.sources.sarmaaya.time.sleep", lambda _: None)

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(MarketDataError, match="did not respond in time"):
        fetch_price_history(
            "FFC", 7, base_url=BASE, timeout_seconds=5, retries=0, transport=_transport(handler)
        )


def test_client_errors_are_not_retried() -> None:
    calls = {"n": 0}

    def handler(_: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(404, content=b"{}")

    with pytest.raises(MarketDataError, match="HTTP 404"):
        fetch_price_history(
            "FFC", 7, base_url=BASE, timeout_seconds=5, retries=3, transport=_transport(handler)
        )
    assert calls["n"] == 1


@pytest.mark.parametrize("days", [0, -1, sarmaaya.MAX_DAYS + 1])
def test_day_range_is_bounded(days: int) -> None:
    with pytest.raises(MarketDataError, match="days must be"):
        fetch_price_history("FFC", days, base_url=BASE, timeout_seconds=5, retries=0)
