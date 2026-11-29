"""The Ollama adapter against a MOCKED transport (no model is run)."""

import json

import httpx
import pytest

from finura.llm.ollama import OllamaChatModel
from finura.llm.provider import Chunk, Delta, Finished, LlmError, Role, Turn


def model(transport: httpx.MockTransport) -> OllamaChatModel:
    return OllamaChatModel(
        base_url="http://ollama.example/",
        model="qwen3:4b",
        timeout_seconds=5,
        context_tokens=8192,
        max_tokens=2048,
        transport=transport,
    )


def ndjson(*lines: dict[str, object] | str) -> httpx.MockTransport:
    body = "".join((line if isinstance(line, str) else json.dumps(line)) + "\n" for line in lines)
    return httpx.MockTransport(lambda _: httpx.Response(200, text=body))


def message(*, content: str = "", thinking: str | None = None) -> dict[str, object]:
    found: dict[str, object] = {"role": "assistant", "content": content}
    if thinking is not None:
        found["thinking"] = thinking
    return {"model": "qwen3:4b", "message": found, "done": False}


def done(reason: str = "stop") -> dict[str, object]:
    return {
        "model": "qwen3:4b",
        "message": {"role": "assistant", "content": ""},
        "done": True,
        "done_reason": reason,
    }


def chunks(transport: httpx.MockTransport) -> list[Chunk]:
    return list(model(transport).stream("facts", [Turn(Role.USER, "How did revenue change?")]))


def test_the_request_streams_the_system_prompt_turns_and_limits() -> None:
    sent: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url == "http://ollama.example/api/chat"
        sent.append(json.loads(request.content))
        return httpx.Response(200, text=json.dumps(done()) + "\n")

    assert chunks(httpx.MockTransport(handler)) == [Finished("ollama/qwen3:4b", truncated=False)]
    (body,) = sent
    assert body["messages"] == [
        {"role": "system", "content": "facts"},
        {"role": "user", "content": "How did revenue change?"},
    ]
    assert body["stream"] is True
    assert "think" not in body  # unset, so Ollama returns reasoning separately
    assert body["options"] == {"temperature": 0.2, "num_ctx": 8192, "num_predict": 2048}


def test_reasoning_and_answer_arrive_as_separate_deltas() -> None:
    found = chunks(
        ndjson(
            message(thinking="Revenue rose"),
            message(thinking=" by a third."),
            "",
            message(content="Revenue grew"),
            message(content=" strongly."),
            done(),
        )
    )
    assert found == [
        Delta("Revenue rose", thinking=True),
        Delta(" by a third.", thinking=True),
        Delta("Revenue grew", thinking=False),
        Delta(" strongly.", thinking=False),
        Finished("ollama/qwen3:4b", truncated=False),
    ]


def test_an_answer_cut_short_is_marked() -> None:
    found = chunks(ndjson(message(content="Revenue grew by"), done("length")))
    assert found[-1] == Finished("ollama/qwen3:4b", truncated=True)


@pytest.mark.parametrize(
    ("transport", "text"),
    [
        (httpx.MockTransport(lambda _: httpx.Response(404, text="{}")), "answered HTTP 404"),
        (ndjson("<html>"), "invalid response"),
        (ndjson(message(content="Rev"), {"error": "out of memory"}), "reported an error"),
        (ndjson(message(content="Revenue")), "stopped before finishing"),
    ],
)
def test_failures_are_safe_to_show(transport: httpx.MockTransport, text: str) -> None:
    with pytest.raises(LlmError, match=text):
        chunks(transport)


def test_an_unreachable_server_is_not_retried() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        raise httpx.ConnectError("refused")

    with pytest.raises(LlmError, match=r"Ollama \(qwen3:4b\) could not be reached"):
        chunks(httpx.MockTransport(handler))
    assert len(calls) == 1


def test_a_stalled_model_times_out() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("no chunk")

    with pytest.raises(LlmError, match="did not respond in time"):
        chunks(httpx.MockTransport(handler))


def test_a_dropped_connection_is_not_reported_as_unreachable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.RemoteProtocolError("peer closed connection")

    with pytest.raises(LlmError, match="closed the connection before finishing"):
        chunks(httpx.MockTransport(handler))
