import json
import logging

import pytest
from pydantic import SecretStr, ValidationError

from finura.companies.service import normalize_alias
from finura.core.config import Settings
from finura.core.errors import ConfigurationError
from finura.core.logging import JsonFormatter

DATABASE_URL = "postgresql+psycopg://finura:s3cret-password@localhost:5432/finura"


def test_database_password_is_not_exposed_in_settings_repr() -> None:
    settings = Settings(database_url=SecretStr(DATABASE_URL))
    assert "s3cret-password" not in repr(settings)
    assert "s3cret-password" not in str(settings.model_dump())


def test_validated_database_url_accepts_postgres() -> None:
    settings = Settings(database_url=SecretStr(DATABASE_URL))
    assert settings.validated_database_url() == DATABASE_URL


def test_validated_database_url_rejects_non_postgres() -> None:
    settings = Settings(database_url=SecretStr("mysql://user:pw@localhost/finura"))
    with pytest.raises(ValidationError):
        settings.validated_database_url()


def test_missing_database_url_fails_only_when_needed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FINURA_DATABASE_URL", raising=False)
    settings = Settings(_env_file=None)
    with pytest.raises(ConfigurationError, match="FINURA_DATABASE_URL"):
        settings.validated_database_url()


def test_operator_actor_defaults_to_owner(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FINURA_OPERATOR_NAME", raising=False)
    assert Settings(_env_file=None).operator_actor == "api:owner"
    assert Settings(_env_file=None, operator_name="bilal").operator_actor == "api:bilal"


@pytest.mark.parametrize("name", ["", "Bilal", "api:bilal", "-bilal", "x" * 65])
def test_invalid_operator_name_is_rejected(name: str) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, operator_name=name)


def test_json_formatter_includes_extra_fields() -> None:
    record = logging.LogRecord("finura.test", logging.INFO, __file__, 1, "hello", None, None)
    record.run_id = "abc"
    payload = json.loads(JsonFormatter().format(record))
    assert payload["message"] == "hello"
    assert payload["level"] == "INFO"
    assert payload["run_id"] == "abc"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("  Fauji   Fertilizer\tCompany ", "fauji fertilizer company"),
        ("FFC", "ffc"),
        ("   ", ""),
    ],
)
def test_normalize_alias(raw: str, expected: str) -> None:
    assert normalize_alias(raw) == expected
