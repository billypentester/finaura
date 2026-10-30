"""Fetching from remote sources: timeouts, bounded retries, safe error messages."""

import time

import httpx

from finura.core.errors import UpstreamError

USER_AGENT = "Finura/0.1 (research tool)"
RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})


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
    """GET ``url``; retry only timeouts, connection failures and 429/5xx.

    Raises ``error`` with a message naming ``source_name`` and never the
    network details, so it is safe to show users.
    """
    headers = {"Accept": accept, "User-Agent": USER_AGENT}
    last_error = "no attempt made"
    with httpx.Client(timeout=timeout_seconds, transport=transport, headers=headers) as client:
        for attempt in range(retries + 1):
            if attempt:
                time.sleep(min(2**attempt, 8))
            try:
                response = client.get(url, params=params)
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
