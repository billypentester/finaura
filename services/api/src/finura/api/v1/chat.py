"""The AI analyst: a question about one company, answered from its brief."""

import logging
from collections.abc import Iterator
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from finura.api.deps import JobSessionFactoryDep, SettingsDep
from finura.api.errors import ErrorBody, ErrorResponse, request_id
from finura.chat import service
from finura.chat.schemas import (
    ChatAnswerRead,
    ChatDeltaEvent,
    ChatDoneEvent,
    ChatErrorEvent,
    ChatEvent,
    ChatQuestion,
)
from finura.financials.enums import StatementScope
from finura.llm.configured import chat_model
from finura.llm.provider import ChatModel, Delta, LlmError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/companies/{symbol}/chat", tags=["chat"])

NDJSON = "application/x-ndjson"


def get_chat_model(settings: SettingsDep) -> ChatModel:
    return chat_model(settings)


ChatModelDep = Annotated[ChatModel, Depends(get_chat_model)]


def _events(events: Iterator[Delta | service.Answer], request_ref: str | None) -> Iterator[str]:
    try:
        for event in events:
            line: ChatDeltaEvent | ChatDoneEvent
            if isinstance(event, Delta):
                line = ChatDeltaEvent(
                    type="thinking" if event.thinking else "answer", text=event.text
                )
            else:
                line = ChatDoneEvent(answer=ChatAnswerRead.from_answer(event))
            yield line.model_dump_json() + "\n"
    except LlmError as exc:
        logger.info("analyst failed", extra={"code": exc.code, "request_id": request_ref})
        error = ErrorBody(code=exc.code, message=exc.message, request_id=request_ref)
        yield ChatErrorEvent(error=error).model_dump_json() + "\n"
    except Exception:
        # The response has started, so the failure is reported in the stream.
        logger.exception("analyst failed unexpectedly", extra={"request_id": request_ref})
        error = ErrorBody(
            code="internal_error", message="An internal error occurred.", request_id=request_ref
        )
        yield ChatErrorEvent(error=error).model_dump_json() + "\n"


@router.post(
    "",
    response_class=StreamingResponse,
    responses={
        200: {
            "model": ChatEvent,
            "content": {NDJSON: {}},
            "description": "NDJSON: one ChatEvent per line, ending with a done or error event.",
        },
        **{code: {"model": ErrorResponse} for code in (404, 422, 502)},
    },
)
def ask(
    request: Request,
    session_factory: JobSessionFactoryDep,
    model: ChatModelDep,
    symbol: str,
    body: ChatQuestion,
    scope: StatementScope | None = None,
) -> StreamingResponse:
    """Answer a question from the company brief, streamed as it is written.

    The last line is the checked answer, with the figures Finura could not find
    in its data, or an error (``llm_unavailable`` when the model cannot be
    reached or stalls; see ``FINURA_LLM_*``, ``FINURA_OLLAMA_*`` and
    ``FINURA_GEMINI_*``). 502 before streaming when the chosen model is not
    configured.
    """
    facts = service.grounding(session_factory, company_symbol=symbol, scope=scope)
    events = service.answer(model, facts, body.question)
    return StreamingResponse(_events(events, request_id(request)), media_type=NDJSON)
