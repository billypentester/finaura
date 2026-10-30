"""The authenticated principal, so clients can show what a token may do."""

from fastapi import APIRouter
from pydantic import BaseModel

from finura.api.auth import PrincipalDep
from finura.api.errors import ErrorResponse
from finura.core.security import Role

router = APIRouter(prefix="/me", tags=["auth"])


class PrincipalRead(BaseModel):
    name: str
    roles: list[Role]


@router.get("", response_model=PrincipalRead, responses={401: {"model": ErrorResponse}})
def me(principal: PrincipalDep) -> PrincipalRead:
    return PrincipalRead(name=principal.name, roles=sorted(principal.roles))
