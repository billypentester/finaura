"""The AI analyst endpoint, on a SYNTHETIC document and a MOCKED model."""

import json
from collections.abc import Iterator, Sequence

import pytest
from fastapi.testclient import TestClient

from finura.api.v1.chat import get_chat_model
from finura.financials.enums import StatementType
from finura.ingestion import review
from finura.ingestion.models import CandidateStatus
from finura.llm.provider import Chunk, Delta, Finished, LlmError, Turn
from tests.fixtures.synthetic_reports import quarterly_report
from tests.integration.conftest import ACTOR, Pipeline

pytestmark = pytest.mark.integration


class MockedModel:
    """Streams fixed chunks, then fails if told to, and records what it was given."""

    def __init__(self, *chunks: Chunk, failure: LlmError | None = None) -> None:
        self.chunks = chunks
        self.failure = failure
        self.prompts: list[tuple[str, Sequence[Turn]]] = []

    @property
    def name(self) -> str:
        return "mocked"

    def stream(self, system: str, turns: Sequence[Turn]) -> Iterator[Chunk]:
        self.prompts.append((system, turns))
        yield from self.chunks
        if self.failure is not None:
            raise self.failure


@pytest.fixture
def reviewed(pipeline: Pipeline) -> Pipeline:
    job = pipeline.ingest(quarterly_report())
    for candidate in pipeline.candidates(job, status=CandidateStatus.PENDING_REVIEW):
        if candidate.statement_type is StatementType.PROFIT_OR_LOSS:
            review.approve_candidate(
                pipeline.session, candidate.id, actor=ACTOR, note="test", acknowledge_warnings=True
            )
    return pipeline


def _ask(client: TestClient, model: MockedModel, question: str) -> list[dict[str, object]]:
    client.app.dependency_overrides[get_chat_model] = lambda: model  # type: ignore[attr-defined]
    response = client.post("/api/v1/companies/synth/chat", json={"question": question})
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("application/x-ndjson")
    return [json.loads(line) for line in response.text.splitlines()]


def test_the_answer_streams_from_the_fact_sheet_and_unchecked_figures_are_listed(
    client: TestClient, reviewed: Pipeline
) -> None:
    model = MockedModel(
        Delta("Revenue is in the facts.", thinking=True),
        Delta("Revenue was strong; ", thinking=False),
        Delta("it grew 123.45% (worked out by the model).", thinking=False),
        Finished("mocked", truncated=False),
    )
    events = _ask(client, model, "How is revenue trending?")

    ((system, turns),) = model.prompts
    assert "using ONLY the facts below" in system
    assert "SYNTH: " in system
    assert "Income statement, quarterly (PKR m unless stated)" in system
    # No model run: the sheet says how Finura would calculate intrinsic value.
    assert "Intrinsic value per share: none yet." in system
    assert "Never make up a value" in system
    # SYNTH is a fertilizer company: that sector's focus and data gaps, no other sector's.
    assert "Sector focus (fertilizer)" in system
    assert "Sector focus (oil and gas" not in system
    assert 'End with one line "Confidence: High"' in system
    assert [turn.content for turn in turns] == ["How is revenue trending?"]

    assert [(e["type"], e.get("text")) for e in events[:3]] == [
        ("thinking", "Revenue is in the facts."),
        ("answer", "Revenue was strong; "),
        ("answer", "it grew 123.45% (worked out by the model)."),
    ]
    done = events[-1]
    assert done["type"] == "done"
    answer = done["answer"]
    assert isinstance(answer, dict)
    assert answer["symbol"] == "SYNTH"
    assert answer["answer"] == "Revenue was strong; it grew 123.45% (worked out by the model)."
    # The number alone, as the field has always listed it; the check gives the whole figure.
    assert answer["unsupported_figures"] == ["123.45"]
    assert answer["figure_checks"] == [
        {
            "figure": "123.45%",
            "issue": "unsupported",
            "message": "123.45% is not in Finura's data for SYNTH.",
            "expected": [],
        }
    ]
    assert answer["facts"] == system.split("Facts:\n", 1)[1]
    assert "not investment advice" in answer["disclaimer"]


@pytest.mark.parametrize(
    ("model", "message"),
    [
        (
            MockedModel(
                failure=LlmError("Ollama (qwen3:4b) could not be reached (after 1 attempts)")
            ),
            "could not be reached",
        ),
        (
            MockedModel(Delta("Thinking...", thinking=True), Finished("mocked", truncated=True)),
            "whole output budget",
        ),
        (MockedModel(Delta("Half an ans", thinking=False)), "stopped before finishing"),
    ],
)
def test_a_failed_answer_ends_the_stream_with_an_error(
    client: TestClient, reviewed: Pipeline, model: MockedModel, message: str
) -> None:
    last = _ask(client, model, "Outlook?")[-1]
    assert last["type"] == "error"
    error = last["error"]
    assert isinstance(error, dict)
    assert error["code"] == "llm_unavailable"
    assert message in error["message"]


def test_figures_from_the_question_are_reported_apart(
    client: TestClient, reviewed: Pipeline
) -> None:
    model = MockedModel(
        Delta("A target of PKR 999.99 is not in Finura's data.", thinking=False),
        Finished("mocked", truncated=False),
    )
    answer = _ask(client, model, "Is PKR 999.99 a fair target?")[-1]["answer"]

    assert isinstance(answer, dict)
    assert answer["unsupported_figures"] == []
    assert [(c["figure"], c["issue"]) for c in answer["figure_checks"]] == [
        ("999.99", "from_question")
    ]


def test_questions_and_companies_are_checked_before_streaming(
    client: TestClient, reviewed: Pipeline
) -> None:
    model = MockedModel()
    client.app.dependency_overrides[get_chat_model] = lambda: model  # type: ignore[attr-defined]
    assert client.post("/api/v1/companies/SYNTH/chat", json={"question": "  "}).status_code == 422
    too_long = {"question": "x" * 501}
    assert client.post("/api/v1/companies/SYNTH/chat", json=too_long).status_code == 422
    assert client.post("/api/v1/companies/NOPE/chat", json={"question": "x"}).status_code == 404
    assert model.prompts == []
