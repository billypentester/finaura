"""Fetching from remote sources: timeouts, bounded retries, safe error messages."""

import time

import httpx

from finura.core.errors import UpstreamError

USER_AGENT = "Finura/0.1 (research tool)"
RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})


def client(
    *, accept: str, timeout_seconds: float, transport: httpx.BaseTransport | None = None
) -> httpx.Client:
    """A client for several requests to one source; it keeps the cookies the source sets."""
    headers = {"Accept": accept, "User-Agent": USER_AGENT}
    return httpx.Client(timeout=timeout_seconds, transport=transport, headers=headers)


def send(
    session: httpx.Client,
    method: str,
    url: str,
    *,
    params: dict[str, str | int] | None = None,
    json: object = None,
    data: dict[str, str] | None = None,
    headers: dict[str, str] | None = None,
    retries: int,
    error: type[UpstreamError],
    source_name: str,
) -> httpx.Response:
    """Send a request; retry only timeouts, connection failures and 429/5xx.

    Raises ``error`` with a message naming ``source_name`` and never the
    network details, so it is safe to show users.
    """
    last_error = "no attempt made"
    for attempt in range(retries + 1):
        if attempt:
            time.sleep(min(2**attempt, 8))
        try:
            response = session.request(
                method, url, params=params, json=json, data=data, headers=headers
            )
        except httpx.TimeoutException:
            last_error = f"{source_name} did not respond in time"
            continue
        except httpx.HTTPError:
            last_error = f"{source_name} could not be reached"
            continue
        if response.status_code in RETRYABLE_STATUS:
            last_error = f"{source_name} answered HTTP {response.status_code}"
            continue
        if response.status_code != httpx.codes.OK:
            raise error(f"{source_name} answered HTTP {response.status_code}")
        return response
    raise error(f"{last_error} (after {retries + 1} attempts)")


def get(
    url: str,
    *,
    params: dict[str, str | int] | None = None,
    accept: str,
    timeout_seconds: float,
    retries: int,
    error: type[UpstreamError],
    source_name: str,
    transport: httpx.BaseTransport | None = None,
) -> httpx.Response:
    """GET ``url`` once (with retries; see ``send``)."""
    with client(accept=accept, timeout_seconds=timeout_seconds, transport=transport) as session:
        return send(
            session,
            "GET",
            url,
            params=params,
            retries=retries,
            error=error,
            source_name=source_name,
        )
