from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, Field, RootModel, StringConstraints

from finura.api.errors import ErrorBody
from finura.chat.checker import FigureCheck, FigureIssue
from finura.chat.service import Answer
from finura.financials.enums import StatementScope

MAX_QUESTION_LENGTH = 500


class ChatQuestion(BaseModel):
    question: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_QUESTION_LENGTH)
    ]


class FigureCheckRead(BaseModel):
    """A figure in the answer that the facts do not contain, or attach to something else."""

    figure: str
    """As the answer wrote it."""
    issue: FigureIssue
    message: str
    expected: list[str]
    """What the facts attach to that number, when they have it."""

    @classmethod
    def from_check(cls, check: FigureCheck) -> "FigureCheckRead":
        return cls(
            figure=check.figure,
            issue=check.issue,
            message=check.message,
            expected=list(check.expected),
        )


class ChatAnswerRead(BaseModel):
    symbol: str
    statement_scope: StatementScope
    question: str
    answer: str
    model: str
    """Which model wrote the answer, e.g. ``ollama/qwen3:4b``."""
    truncated: bool
    """The model reached its output limit, so the answer may be cut short."""
    unsupported_figures: list[str]
    """Figures in the answer that Finura's data does not contain, as written."""
    figure_checks: list[FigureCheckRead]
    """Every figure flagged by the check: not in the facts, from the question, or attached
    to another metric, company, period, model, case or side of the price."""
    brief_version: str
    brief_generated_at: AwareDatetime
    facts: str
    """Exactly what the model was given."""
    disclaimer: str

    @classmethod
    def from_answer(cls, answer: Answer) -> "ChatAnswerRead":
        return cls(
            symbol=answer.grounding.symbol,
            statement_scope=answer.grounding.scope,
            question=answer.question,
            answer=answer.text,
            model=answer.model,
            truncated=answer.truncated,
            unsupported_figures=answer.unsupported_figures,
            figure_checks=[FigureCheckRead.from_check(c) for c in answer.figure_checks],
            brief_version=answer.grounding.brief_version,
            brief_generated_at=answer.grounding.brief_generated_at,
            facts=answer.grounding.facts,
            disclaimer=answer.disclaimer,
        )


class ChatDeltaEvent(BaseModel):
    """Text as the model writes it: its reasoning, or part of its answer."""

    type: Literal["thinking", "answer"]
    text: str


class ChatDoneEvent(BaseModel):
    """The finished, checked answer; always the last line of a successful stream."""

    type: Literal["done"] = "done"
    answer: ChatAnswerRead


class ChatErrorEvent(BaseModel):
    """The model failed after the stream started; the last line."""

    type: Literal["error"] = "error"
    error: ErrorBody


class ChatEvent(RootModel[ChatDeltaEvent | ChatDoneEvent | ChatErrorEvent]):
    """One line of the analyst's NDJSON stream."""

    root: Annotated[ChatDeltaEvent | ChatDoneEvent | ChatErrorEvent, Field(discriminator="type")]
