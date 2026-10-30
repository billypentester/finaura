"""Mapping of domain errors to safe HTTP responses."""

import logging

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException

from finura.core.errors import (
    AuthenticationError,
    ConflictError,
    DomainValidationError,
    FinuraError,
    InvalidDocumentError,
    InvalidStateTransitionError,
    NotFoundError,
    PayloadTooLargeError,
    PermissionDeniedError,
    UnsupportedMediaTypeError,
    UpstreamError,
)

logger = logging.getLogger(__name__)

_STATUS_BY_ERROR: dict[type[FinuraError], int] = {
    NotFoundError: status.HTTP_404_NOT_FOUND,
    ConflictError: status.HTTP_409_CONFLICT,
    InvalidStateTransitionError: status.HTTP_409_CONFLICT,
    DomainValidationError: status.HTTP_422_UNPROCESSABLE_CONTENT,
    InvalidDocumentError: status.HTTP_422_UNPROCESSABLE_CONTENT,
    AuthenticationError: status.HTTP_401_UNAUTHORIZED,
    PermissionDeniedError: status.HTTP_403_FORBIDDEN,
    PayloadTooLargeError: status.HTTP_413_CONTENT_TOO_LARGE,
    UnsupportedMediaTypeError: status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
    UpstreamError: status.HTTP_502_BAD_GATEWAY,
}


class ErrorBody(BaseModel):
    code: str
    message: str
    request_id: str | None


class ErrorResponse(BaseModel):
    error: ErrorBody


def _request_id(request: Request) -> str | None:
    value = getattr(request.state, "request_id", None)
    return value if isinstance(value, str) else None


def _respond(request: Request, status_code: int, code: str, message: str) -> JSONResponse:
    body = ErrorResponse(
        error=ErrorBody(code=code, message=message, request_id=_request_id(request))
    )
    return JSONResponse(status_code=status_code, content=body.model_dump())


def _describe_validation_errors(exc: RequestValidationError) -> str:
    # Field locations and messages only: submitted values are never echoed back.
    problems = [
        f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}" for error in exc.errors()
    ]
    return "Invalid request. " + "; ".join(problems)


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(RequestValidationError)
    async def handle_request_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        return _respond(
            request,
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "invalid_request",
            _describe_validation_errors(exc),
        )

    @app.exception_handler(HTTPException)
    async def handle_http_exception(request: Request, exc: HTTPException) -> JSONResponse:
        code = "not_found" if exc.status_code == status.HTTP_404_NOT_FOUND else "http_error"
        return _respond(request, exc.status_code, code, str(exc.detail))

    @app.exception_handler(FinuraError)
    async def handle_domain_error(request: Request, exc: FinuraError) -> JSONResponse:
        status_code = next(
            (_STATUS_BY_ERROR[cls] for cls in type(exc).__mro__ if cls in _STATUS_BY_ERROR),
            status.HTTP_500_INTERNAL_SERVER_ERROR,
        )
        logger.info(
            "domain error",
            extra={"code": exc.code, "context": exc.context, "request_id": _request_id(request)},
        )
        if status_code == status.HTTP_500_INTERNAL_SERVER_ERROR:
            # Unmapped errors may carry internal detail; upstream (502) messages are safe.
            return _respond(request, status_code, "internal_error", "An internal error occurred.")
        response = _respond(request, status_code, exc.code, exc.message)
        if isinstance(exc, AuthenticationError):
            response.headers["WWW-Authenticate"] = "Bearer"
        return response

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        logger.exception(
            "unhandled error", extra={"request_id": _request_id(request)}, exc_info=exc
        )
        return _respond(
            request,
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "internal_error",
            "An internal error occurred.",
        )
