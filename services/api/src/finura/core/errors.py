"""Domain error hierarchy.

Services raise these errors; the API layer maps them to HTTP responses with a
stable machine-readable ``code`` and a message that is safe to show to clients.
Internal details belong in ``context`` (logged, never returned).
"""

from typing import Any


class FinuraError(Exception):
    code: str = "internal_error"

    def __init__(self, message: str, *, context: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.context = context or {}


class ConfigurationError(FinuraError):
    code = "configuration_error"


class NotFoundError(FinuraError):
    code = "not_found"


class ConflictError(FinuraError):
    code = "conflict"


class DomainValidationError(FinuraError):
    code = "validation_error"


class InvalidStateTransitionError(FinuraError):
    code = "invalid_state_transition"


class AuthenticationError(FinuraError):
    code = "unauthenticated"


class PermissionDeniedError(FinuraError):
    code = "forbidden"


class PayloadTooLargeError(FinuraError):
    code = "payload_too_large"


class UnsupportedMediaTypeError(FinuraError):
    code = "unsupported_media_type"


class InvalidDocumentError(FinuraError):
    """An uploaded file is not a usable document (corrupt, encrypted, too many pages)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class UpstreamError(FinuraError):
    """An external data source failed or returned unusable data."""

    code = "upstream_unavailable"
