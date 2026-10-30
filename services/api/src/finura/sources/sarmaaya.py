"""Adapter for the Sarmaaya price-history API (beta, unauthenticated).

``GET {base}/api/stocks/price-history/{SYMBOL}?days={n}`` returns
``{"success": true, "message": ..., "response": [{"symbol", "price", "date",
"volume", "marketCap"}, ...]}``, newest first, one row per trading day.

Numbers are parsed as exact decimals (JSON floats would corrupt prices such as
561.05). Every row is validated; a malformed response fails as a whole rather
than being partially accepted. See the ``sarmaaya_price_history`` source entry
for how this source may be used.
"""

import json
import re
import time
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

import httpx

from finura.core.errors import UpstreamError

SOURCE_CODE = "sarmaaya_price_history"
MAX_DAYS = 3650
PSX_TIME = timezone(timedelta(hours=5), "PKT")
_SYMBOL = re.compile(r"^[A-Z0-9]{1,12}$")
_RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})


class MarketDataError(UpstreamError):
    """The price source could not be used. The message is safe to show users."""

    code = "market_data_unavailable"


@dataclass(frozen=True)
class PriceRow:
    symbol: str
    trade_date: date
    price: Decimal
    volume: int | None
    market_cap: Decimal | None
    raw: dict[str, Any]


@dataclass(frozen=True)
class PriceHistory:
    symbol: str
    url: str
    retrieved_at: datetime
    rows: tuple[PriceRow, ...]


def psx_today(now: datetime) -> date:
    return now.astimezone(PSX_TIME).date()


def validate_symbol(symbol: str) -> str:
    cleaned = symbol.strip().upper()
    if not _SYMBOL.match(cleaned):
        raise MarketDataError(f"'{symbol}' is not a valid PSX symbol")
    return cleaned


def _decimal(value: object, field: str, index: int) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, Decimal | int):
        raise MarketDataError(f"row {index}: '{field}' is not a number")
    number = Decimal(value)
    if not number.is_finite():
        raise MarketDataError(f"row {index}: '{field}' is not finite")
    return number


def parse_response(body: bytes, symbol: str) -> list[PriceRow]:
    try:
        payload = json.loads(body, parse_float=Decimal)
    except ValueError as exc:
        raise MarketDataError("the price source returned invalid JSON") from exc
    if not isinstance(payload, dict) or payload.get("success") is not True:
        message = payload.get("message") if isinstance(payload, dict) else None
        raise MarketDataError(f"the price source reported a failure: {message or 'no detail'}")
    items = payload.get("response")
    if not isinstance(items, list):
        raise MarketDataError("the price source returned no price list")

    rows: list[PriceRow] = []
    seen: set[date] = set()
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise MarketDataError(f"row {index}: not an object")
        if str(item.get("symbol", "")).upper() != symbol:
            raise MarketDataError(f"row {index}: symbol {item.get('symbol')!r} is not {symbol}")
        try:
            trade_date = date.fromisoformat(str(item["date"])[:10])
        except (KeyError, ValueError) as exc:
            raise MarketDataError(f"row {index}: missing or invalid date") from exc
        if trade_date in seen:
            raise MarketDataError(f"row {index}: duplicate date {trade_date.isoformat()}")
        seen.add(trade_date)
        price = _decimal(item.get("price"), "price", index)
        if price <= 0:
            raise MarketDataError(f"row {index}: price must be positive")
        volume = item.get("volume")
        if volume is not None and (not isinstance(volume, int) or volume < 0):
            raise MarketDataError(f"row {index}: invalid volume")
        market_cap = item.get("marketCap")
        rows.append(
            PriceRow(
                symbol=symbol,
                trade_date=trade_date,
                price=price,
                volume=volume,
                market_cap=None if market_cap is None else _decimal(market_cap, "marketCap", index),
                raw={key: str(value) for key, value in item.items()},
            )
        )
    return rows


def fetch_price_history(
    symbol: str,
    days: int,
    *,
    base_url: str,
    timeout_seconds: float,
    retries: int,
    transport: httpx.BaseTransport | None = None,
) -> PriceHistory:
    """Fetch and validate ``days`` of daily prices. Raises ``MarketDataError``."""
    symbol = validate_symbol(symbol)
    if not 1 <= days <= MAX_DAYS:
        raise MarketDataError(f"days must be between 1 and {MAX_DAYS}")
    url = f"{base_url.rstrip('/')}/api/stocks/price-history/{symbol}"
    headers = {"Accept": "application/json", "User-Agent": "Finura/0.1 (research tool)"}
    last_error = "no attempt made"
    with httpx.Client(timeout=timeout_seconds, transport=transport, headers=headers) as client:
        for attempt in range(retries + 1):
            if attempt:
                time.sleep(min(2**attempt, 8))
            try:
                response = client.get(url, params={"days": days})
            except httpx.TimeoutException:
                last_error = "the price source did not respond in time"
                continue
            except httpx.HTTPError:
                last_error = "the price source could not be reached"
                continue
            if response.status_code in _RETRYABLE_STATUS:
                last_error = f"the price source answered HTTP {response.status_code}"
                continue
            if response.status_code != httpx.codes.OK:
                raise MarketDataError(f"the price source answered HTTP {response.status_code}")
            return PriceHistory(
                symbol=symbol,
                url=str(response.url),
                retrieved_at=datetime.now(UTC),
                rows=tuple(parse_response(response.content, symbol)),
            )
    raise MarketDataError(f"{last_error} (after {retries + 1} attempts)")
