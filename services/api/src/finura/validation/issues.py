"""Problems found while normalizing or validating a candidate fact."""

from dataclasses import asdict, dataclass
from enum import StrEnum
from typing import Any


class Severity(StrEnum):
    ERROR = "error"
    """Blocks approval. The candidate can only be rejected."""
    WARNING = "warning"
    """Approval requires the reviewer to acknowledge it explicitly."""


@dataclass(frozen=True)
class Issue:
    code: str
    severity: Severity
    message: str

    def to_json(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> "Issue":
        return cls(code=data["code"], severity=Severity(data["severity"]), message=data["message"])


def error(code: str, message: str) -> Issue:
    return Issue(code, Severity.ERROR, message)


def warning(code: str, message: str) -> Issue:
    return Issue(code, Severity.WARNING, message)


def has_errors(issues: list[Issue]) -> bool:
    return any(issue.severity is Severity.ERROR for issue in issues)
