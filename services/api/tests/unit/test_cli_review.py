"""Reviewer identity for the batch-review CLI."""

import io
import sys

import pytest
from pydantic import TypeAdapter

from finura import cli_review
from finura.core.config import Settings
from finura.core.errors import AuthenticationError, PermissionDeniedError
from tests.conftest import TOKENS


@pytest.fixture(autouse=True)
def no_terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))  # not a TTY: never prompt in tests
    monkeypatch.delenv(cli_review.TOKEN_VARIABLE, raising=False)


def test_reviewer_token_from_environment(
    unit_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(cli_review.TOKEN_VARIABLE, TOKENS["reviewer"])
    assert cli_review.reviewer(unit_settings).actor == "api:reviewer"


def test_missing_token_is_refused(unit_settings: Settings) -> None:
    with pytest.raises(AuthenticationError, match="FINURA_REVIEW_TOKEN"):
        cli_review.reviewer(unit_settings)


def test_invalid_token_is_refused_without_echoing_it(
    unit_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(cli_review.TOKEN_VARIABLE, "not-a-real-token")
    with pytest.raises(AuthenticationError) as raised:
        cli_review.reviewer(unit_settings)
    assert "not-a-real-token" not in raised.value.message


def test_token_without_review_role_is_refused(
    unit_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(cli_review.TOKEN_VARIABLE, TOKENS["ingestor"])
    with pytest.raises(PermissionDeniedError, match="review"):
        cli_review.reviewer(unit_settings)


def test_token_command_prints_a_quoted_env_line_that_parses(
    capsys: pytest.CaptureFixture[str],
) -> None:
    from finura import cli  # noqa: PLC0415
    from finura.core.security import PrincipalConfig, Role, hash_token  # noqa: PLC0415

    assert cli.main(["token", "--name", "bilal", "--roles", "review"]) == 0
    lines = capsys.readouterr().out.splitlines()
    token = lines[0].rsplit(" ", 1)[1]
    env_line = next(line for line in lines if line.startswith("FINURA_API_PRINCIPALS="))
    value = env_line.split("=", 1)[1]
    assert value.startswith("'[")
    assert value.endswith("]'")
    (principal,) = TypeAdapter(list[PrincipalConfig]).validate_json(value.strip("'"))
    assert principal.name == "bilal"
    assert principal.roles == frozenset({Role.REVIEW})
    assert principal.token_sha256 == hash_token(token)
