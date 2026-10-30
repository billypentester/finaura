"""Bearer-token authentication and role checks for protected endpoints."""

from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from finura.core.config import Settings
from finura.core.errors import AuthenticationError, PermissionDeniedError
from finura.core.security import Principal, Role, authenticate

_bearer = HTTPBearer(auto_error=False, description="Finura API token")


def get_app_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


SettingsDep = Annotated[Settings, Depends(get_app_settings)]


def get_principal(
    settings: SettingsDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> Principal:
    if credentials is None:
        raise AuthenticationError("authentication required")
    principal = authenticate(credentials.credentials, settings.api_principals)
    if principal is None:
        raise AuthenticationError("invalid token")
    return principal


PrincipalDep = Annotated[Principal, Depends(get_principal)]


def require_role(role: Role) -> Callable[[Principal], Principal]:
    def dependency(principal: PrincipalDep) -> Principal:
        if role not in principal.roles:
            raise PermissionDeniedError(f"the '{role.value}' role is required")
        return principal

    return dependency


IngestorDep = Annotated[Principal, Depends(require_role(Role.INGEST))]
ReviewerDep = Annotated[Principal, Depends(require_role(Role.REVIEW))]
