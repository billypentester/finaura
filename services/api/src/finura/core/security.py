"""API principals and token verification.

Finura has no user accounts yet (they arrive with the chat workspace). Until
then, write and review operations are protected by static bearer tokens
configured in ``FINURA_API_PRINCIPALS``. Only the SHA-256 of each token is
configured, so a leaked environment does not leak usable tokens.
"""

import hashlib
import hmac
import secrets
from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints


class Role(StrEnum):
    INGEST = "ingest"
    """Register documents and start ingestion jobs."""
    REVIEW = "review"
    """Approve or reject candidate facts."""


class PrincipalConfig(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9_.-]{0,63}$")]
    token_sha256: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
    roles: frozenset[Role]


@dataclass(frozen=True)
class Principal:
    name: str
    roles: frozenset[Role]

    @property
    def actor(self) -> str:
        """Identifier recorded in audit trails."""
        return f"api:{self.name}"


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def generate_token() -> str:
    return secrets.token_urlsafe(32)


def authenticate(token: str, principals: list[PrincipalConfig]) -> Principal | None:
    candidate = hash_token(token)
    match: PrincipalConfig | None = None
    # Compare against every principal so timing does not reveal which one matched.
    for config in principals:
        if hmac.compare_digest(candidate, config.token_sha256):
            match = config
    return Principal(name=match.name, roles=match.roles) if match else None
