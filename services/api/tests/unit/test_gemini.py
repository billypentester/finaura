"""The Gemini adapter against a MOCKED transport (no model is called)."""

import json
from collections.abc import Iterator

import httpx
import pytest
from pydantic import SecretStr

from finura.core.config import LlmProvider, Settings
from finura.llm import gemini
from finura.llm.configured import chat_model
from finura.llm.gemini import GeminiChatModel
from finura.llm.ollama import OllamaChatModel
from finura.llm.provider import Chunk, Delta, Finished, LlmError, Role, Turn

URL = "https://gemini.example/v1beta/models/gemini-3.1-flash-lite:streamGenerateContent"


def model(transport: httpx.MockTransport, *, retries: int = 0) -> GeminiChatModel:
    return GeminiChatModel(
        base_url="https://gemini.example/",
        api_key="test-key",
        model="gemini-3.1-flash-lite",
        timeout_seconds=5,
        max_tokens=8192,
        retries=retries,
        transport=transport,
    )


def event(*parts: dict[str, object], finish: str | None = None) -> dict[str, object]:
    candidate: dict[str, object] = {"content": {"role": "model", "parts": list(parts)}}
    if finish is not None:
        candidate["finishReason"] = finish
    return {"candidates": [candidate]}


def sse(*events: dict[str, object] | str) -> httpx.MockTransport:
    lines = [e if isinstance(e, str) else f"data: {json.dumps(e)}" for e in events]
    body = "\r\n\r\n".join(lines) + "\r\n\r\n"
    return httpx.MockTransport(lambda _: httpx.Response(200, text=body))


def chunks(transport: httpx.MockTransport, **kwargs: int) -> list[Chunk]:
    return list(model(transport, **kwargs).stream("facts", [Turn(Role.USER, "Outlook?")]))


def test_the_request_carries_the_prompt_limits_and_the_key_in_a_header() -> None:
    sent: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(200, text=f"data: {json.dumps(event(finish='STOP'))}\n\n")

    assert chunks(httpx.MockTransport(handler)) == [
        Finished("gemini/gemini-3.1-flash-lite", truncated=False)
    ]
    (request,) = sent
    assert str(request.url) == f"{URL}?alt=sse"
    assert request.headers["x-goog-api-key"] == "test-key"
    assert "test-key" not in str(request.url)
    assert json.loads(request.content) == {
        "systemInstruction": {"parts": [{"text": "facts"}]},
        "contents": [{"role": "user", "parts": [{"text": "Outlook?"}]}],
        "generationConfig": {
            "temperature": 0.2,
            "maxOutputTokens": 8192,
            "thinkingConfig": {"includeThoughts": True},
        },
    }


def test_thoughts_and_answer_arrive_as_separate_deltas() -> None:
    found = chunks(
        sse(
            event({"text": "Revenue rose.", "thought": True}),
            event({"text": "Revenue grew"}),
            ": keep-alive comment",
            event({"text": " strongly."}, finish="STOP"),
        )
    )
    assert found == [
        Delta("Revenue rose.", thinking=True),
        Delta("Revenue grew", thinking=False),
        Delta(" strongly.", thinking=False),
        Finished("gemini/gemini-3.1-flash-lite", truncated=False),
    ]


def test_an_answer_cut_short_is_marked() -> None:
    found = chunks(sse(event({"text": "Revenue grew by"}, finish="MAX_TOKENS")))
    assert found[-1] == Finished("gemini/gemini-3.1-flash-lite", truncated=True)


@pytest.mark.parametrize(
    ("transport", "text"),
    [
        (httpx.MockTransport(lambda _: httpx.Response(429, json={})), "rate limit was reached"),
        (httpx.MockTransport(lambda _: httpx.Response(400, json={})), "rejected the request"),
        (httpx.MockTransport(lambda _: httpx.Response(403, json={})), "rejected the API key"),
        (httpx.MockTransport(lambda _: httpx.Response(404, json={})), "has no such model"),
        (sse("data: <html>"), "invalid response"),
        (sse({"error": {"code": 500, "message": "internal"}}), "reported an error"),
        (sse({"promptFeedback": {"blockReason": "SAFETY"}}), r"declined the question \(SAFETY\)"),
        (sse(event({"text": "Rev"}, finish="SAFETY")), r"stopped its answer \(SAFETY\)"),
        (sse(event({"text": "Revenue"})), "stopped before finishing"),
    ],
)
def test_failures_are_safe_to_show(transport: httpx.MockTransport, text: str) -> None:
    with pytest.raises(LlmError, match=text):
        chunks(transport)


def test_a_request_that_fails_before_any_text_is_sent_once_more() -> None:
    calls: list[httpx.Request] = []
    failures = [httpx.ConnectError("name resolution failed"), httpx.ReadTimeout("stalled")]

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if len(calls) == 1:
            raise failures[0]
        return httpx.Response(
            200, text=f"data: {json.dumps(event({'text': 'Hi'}, finish='STOP'))}\n\n"
        )

    found = chunks(httpx.MockTransport(handler), retries=1)
    assert found[0] == Delta("Hi", thinking=False)
    assert len(calls) == 2

    def stalls(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        raise failures[1]

    calls.clear()
    with pytest.raises(LlmError, match="did not respond in time"):
        chunks(httpx.MockTransport(stalls), retries=1)
    assert len(calls) == 2


class _StallsAfterText(httpx.SyncByteStream):
    def __iter__(self) -> Iterator[bytes]:
        yield f"data: {json.dumps(event({'text': 'Revenue'}))}\n\n".encode()
        raise httpx.ReadTimeout("stalled")


def test_a_stall_after_text_is_not_retried() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, stream=_StallsAfterText())

    with pytest.raises(LlmError, match="did not respond in time"):
        chunks(httpx.MockTransport(handler), retries=1)
    assert len(calls) == 1


def test_the_settings_choose_the_provider(unit_settings: Settings) -> None:
    assert isinstance(chat_model(unit_settings), OllamaChatModel)
    with_gemini = unit_settings.model_copy(
        update={"llm_provider": LlmProvider.GEMINI, "gemini_api_key": None}
    )
    with pytest.raises(LlmError, match="FINURA_GEMINI_API_KEY"):
        chat_model(with_gemini)
    configured = with_gemini.model_copy(update={"gemini_api_key": SecretStr("k")})
    assert chat_model(configured).name == f"gemini/{configured.gemini_model}"
    assert gemini.from_settings(configured).name == chat_model(configured).name
