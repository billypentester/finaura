"""Adapter for Google's Gemini API (``streamGenerateContent``, server-sent events).

The API key goes in the ``x-goog-api-key`` header, never the URL, so request
logs do not carry it. Gemini's thought summaries (parts marked ``thought``)
are passed on as reasoning; the rest is the answer. Thinking counts towards
the output limit. The free tier sometimes stalls before answering, so a request
that fails to connect, or sends nothing within the timeout, is sent once more;
once text has streamed, a retry would repeat it.

What is sent: the system prompt (the fact sheet built from the company brief)
and the question. On the free tier Google may use them to improve its products;
see docs/source-policy.md.
"""

import json
import logging
from collections.abc import Iterator, Sequence
from typing import Any

import httpx

from finura.core.config import Settings
from finura.llm.provider import Chunk, Delta, Finished, LlmError, Role, Turn
from finura.sources import http

logger = logging.getLogger(__name__)

DATA = "data:"
# What a refusal means, by status; Gemini's own message stays in the logs.
_REFUSALS = {
    400: "rejected the request (check FINURA_GEMINI_API_KEY and FINURA_GEMINI_MODEL)",
    401: "rejected the API key (FINURA_GEMINI_API_KEY)",
    403: "rejected the API key (FINURA_GEMINI_API_KEY)",
    404: "has no such model (FINURA_GEMINI_MODEL)",
    429: "refused for now: the free tier's rate limit was reached; try again in a minute",
}


def _event(line: str, source: str) -> dict[str, Any]:
    try:
        event = json.loads(line.removeprefix(DATA))
    except ValueError as exc:
        raise LlmError(f"{source} returned an invalid response") from exc
    if not isinstance(event, dict):
        raise LlmError(f"{source} returned an invalid response")
    if "error" in event:
        logger.warning("gemini reported an error", extra={"error": str(event["error"])})
        raise LlmError(f"{source} reported an error while answering")
    return event


def _parts(event: dict[str, Any]) -> tuple[list[dict[str, Any]], str | None]:
    """The event's content parts and its finish reason, if any."""
    candidates = event.get("candidates") or []
    if not candidates:
        blocked = (event.get("promptFeedback") or {}).get("blockReason")
        if blocked:
            raise LlmError(f"Gemini declined the question ({blocked})")
        return [], None
    candidate = candidates[0]
    parts = (candidate.get("content") or {}).get("parts") or []
    return [part for part in parts if isinstance(part, dict)], candidate.get("finishReason")


class GeminiChatModel:
    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        timeout_seconds: float,
        max_tokens: int,
        retries: int,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._url = f"{base_url.rstrip('/')}/v1beta/models/{model}:streamGenerateContent"
        self._api_key = api_key
        self._model = model
        self._timeout_seconds = timeout_seconds
        self._max_tokens = max_tokens
        self._retries = retries
        self._transport = transport

    @property
    def name(self) -> str:
        return f"gemini/{self._model}"

    def _body(self, system: str, turns: Sequence[Turn]) -> dict[str, object]:
        return {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [
                {
                    "role": "model" if turn.role is Role.ASSISTANT else "user",
                    "parts": [{"text": turn.content}],
                }
                for turn in turns
            ],
            "generationConfig": {
                "temperature": 0.2,
                "maxOutputTokens": self._max_tokens,
                "thinkingConfig": {"includeThoughts": True},
            },
        }

    def stream(self, system: str, turns: Sequence[Turn]) -> Iterator[Chunk]:
        source = f"Gemini ({self._model})"
        body = self._body(system, turns)
        for attempt in range(self._retries + 1):
            started = False
            try:
                for chunk in self._stream(source, body):
                    started = True
                    yield chunk
            except (httpx.ConnectError, httpx.TimeoutException) as exc:
                if started or attempt == self._retries:
                    failure = (
                        "could not be reached"
                        if isinstance(exc, httpx.ConnectError)
                        else "did not respond in time"
                    )
                    raise LlmError(f"{source} {failure}") from exc
            else:
                return

    def _stream(self, source: str, body: dict[str, object]) -> Iterator[Chunk]:
        finish: str | None = None
        try:
            with (
                http.client(
                    accept="text/event-stream",
                    timeout_seconds=self._timeout_seconds,
                    transport=self._transport,
                ) as session,
                session.stream(
                    "POST",
                    self._url,
                    params={"alt": "sse"},
                    json=body,
                    headers={"x-goog-api-key": self._api_key},
                ) as response,
            ):
                if response.status_code != httpx.codes.OK:
                    response.read()
                    logger.warning(
                        "gemini refused the request",
                        extra={"status": response.status_code, "body": response.text[:500]},
                    )
                    refusal = _REFUSALS.get(
                        response.status_code, f"answered HTTP {response.status_code}"
                    )
                    raise LlmError(f"{source} {refusal}")
                for line in response.iter_lines():
                    if not line.startswith(DATA):
                        continue
                    parts, reason = _parts(_event(line, source))
                    for part in parts:
                        if text := part.get("text"):
                            yield Delta(str(text), thinking=bool(part.get("thought")))
                    finish = reason or finish
        except (httpx.ConnectError, httpx.TimeoutException):
            raise  # retried by ``stream`` while nothing has streamed
        except (httpx.RemoteProtocolError, httpx.ReadError) as exc:
            raise LlmError(f"{source} closed the connection before finishing its answer") from exc
        except httpx.HTTPError as exc:
            raise LlmError(f"{source} could not be reached") from exc
        if finish is None:
            raise LlmError(f"{source} stopped before finishing its answer")
        if finish not in ("STOP", "MAX_TOKENS"):
            raise LlmError(f"{source} stopped its answer ({finish})")
        yield Finished(model=self.name, truncated=finish == "MAX_TOKENS")


def from_settings(settings: Settings) -> GeminiChatModel:
    if settings.gemini_api_key is None or not settings.gemini_api_key.get_secret_value():
        raise LlmError("the Gemini API key is not set (FINURA_GEMINI_API_KEY)")
    return GeminiChatModel(
        base_url=settings.gemini_base_url,
        api_key=settings.gemini_api_key.get_secret_value(),
        model=settings.gemini_model,
        timeout_seconds=settings.gemini_timeout_seconds,
        max_tokens=settings.gemini_max_tokens,
        retries=1,
    )
