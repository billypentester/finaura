"""Adapter for a local Ollama server (``POST {base}/api/chat``, streamed as NDJSON).

Ollama returns a reasoning model's (qwen3's) reasoning separately from the
answer when ``think`` is left unset, so it is not set. Reasoning counts towards
the output limit. The timeout is the longest wait for the next chunk, which is
longest before the first one, while the model reads the prompt. Requests are
not retried: a retry would start a minutes-long answer again.
"""

import json
import logging
from collections.abc import Iterator, Sequence
from typing import Any

import httpx

from finura.core.config import Settings
from finura.llm.provider import Chunk, Delta, Finished, LlmError, Turn
from finura.sources import http

logger = logging.getLogger(__name__)


def _chunk(line: str, source: str) -> dict[str, Any]:
    try:
        chunk = json.loads(line)
    except ValueError as exc:
        raise LlmError(f"{source} returned an invalid response") from exc
    if not isinstance(chunk, dict):
        raise LlmError(f"{source} returned an invalid response")
    if "error" in chunk:
        logger.warning("ollama reported an error", extra={"error": str(chunk["error"])})
        raise LlmError(f"{source} reported an error while answering")
    return chunk


class OllamaChatModel:
    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        timeout_seconds: float,
        context_tokens: int,
        max_tokens: int,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._url = f"{base_url.rstrip('/')}/api/chat"
        self._model = model
        self._timeout_seconds = timeout_seconds
        self._options = {"temperature": 0.2, "num_ctx": context_tokens, "num_predict": max_tokens}
        self._transport = transport

    @property
    def name(self) -> str:
        return f"ollama/{self._model}"

    def stream(self, system: str, turns: Sequence[Turn]) -> Iterator[Chunk]:
        source = f"Ollama ({self._model})"
        messages = [{"role": "system", "content": system}]
        messages += [{"role": turn.role.value, "content": turn.content} for turn in turns]
        body = {
            "model": self._model,
            "messages": messages,
            "stream": True,
            "options": self._options,
        }
        truncated = False
        try:
            with (
                http.client(
                    accept="application/x-ndjson",
                    timeout_seconds=self._timeout_seconds,
                    transport=self._transport,
                ) as session,
                session.stream("POST", self._url, json=body) as response,
            ):
                if response.status_code != httpx.codes.OK:
                    raise LlmError(f"{source} answered HTTP {response.status_code}")
                for line in response.iter_lines():
                    if not line.strip():
                        continue
                    chunk = _chunk(line, source)
                    message = chunk.get("message") or {}
                    if thinking := message.get("thinking"):
                        yield Delta(str(thinking), thinking=True)
                    if content := message.get("content"):
                        yield Delta(str(content), thinking=False)
                    if chunk.get("done"):
                        truncated = chunk.get("done_reason") == "length"
                        break
                else:
                    raise LlmError(f"{source} stopped before finishing its answer")
        except httpx.TimeoutException as exc:
            raise LlmError(f"{source} did not respond in time") from exc
        except (httpx.RemoteProtocolError, httpx.ReadError) as exc:
            raise LlmError(f"{source} closed the connection before finishing its answer") from exc
        except httpx.HTTPError as exc:
            raise LlmError(f"{source} could not be reached") from exc
        yield Finished(model=self.name, truncated=truncated)


def from_settings(settings: Settings) -> OllamaChatModel:
    return OllamaChatModel(
        base_url=settings.ollama_base_url,
        model=settings.ollama_model,
        timeout_seconds=settings.llm_timeout_seconds,
        context_tokens=settings.llm_context_tokens,
        max_tokens=settings.llm_max_tokens,
    )
