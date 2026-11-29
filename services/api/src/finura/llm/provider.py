"""A provider-independent interface to a chat model.

Finura's numbers never come from a model: it is given figures Finura already
holds and asked to explain them (see ``finura.chat``). Adapters only turn a
system prompt and a conversation into text, streamed as it is written: on a
CPU an answer takes minutes, and no single wait should have to cover all of it.
"""

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from finura.core.errors import UpstreamError


class Role(StrEnum):
    USER = "user"
    ASSISTANT = "assistant"


@dataclass(frozen=True)
class Turn:
    role: Role
    content: str


@dataclass(frozen=True)
class Delta:
    text: str
    thinking: bool
    """Reasoning the model wrote before its answer, not part of the answer."""


@dataclass(frozen=True)
class Finished:
    model: str
    truncated: bool
    """The model stopped at its output limit, so the answer may be cut short."""


Chunk = Delta | Finished


class LlmError(UpstreamError):
    """The model could not answer. The message is safe to show users."""

    code = "llm_unavailable"


class ChatModel(Protocol):
    @property
    def name(self) -> str: ...

    def stream(self, system: str, turns: Sequence[Turn]) -> Iterator[Chunk]:
        """Answer the last user turn: deltas as they are written, then ``Finished``.

        Raises ``LlmError``, possibly after some deltas.
        """
        ...
