"""Test configuration.

Unit tests need nothing external. Integration tests (``@pytest.mark.integration``)
need ``FINURA_TEST_DATABASE_URL`` pointing at a PostgreSQL database whose name
ends in ``_test``; the schema is rebuilt from the Alembic migrations once per
session and every test runs inside a transaction that is rolled back.

Without the URL, integration tests are skipped, unless
``FINURA_REQUIRE_INTEGRATION=1`` (set in CI), in which case they fail.
"""

import os
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import Engine, create_engine, make_url
from sqlalchemy.orm import Session

from finura.api.deps import get_job_session_factory, get_session
from finura.core.config import Environment, LlmProvider, Settings
from finura.db.seed import seed_reference_data
from finura.main import create_app

API_ROOT = Path(__file__).resolve().parents[1]
TEST_DATABASE_URL = os.environ.get("FINURA_TEST_DATABASE_URL")
REQUIRE_INTEGRATION = os.environ.get("FINURA_REQUIRE_INTEGRATION") == "1"


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if TEST_DATABASE_URL or REQUIRE_INTEGRATION:
        return
    skip = pytest.mark.skip(reason="FINURA_TEST_DATABASE_URL is not set")
    for item in items:
        if "integration" in item.keywords:
            item.add_marker(skip)


def _alembic_config(database_url: str) -> Config:
    config = Config(str(API_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(API_ROOT / "migrations"))
    # ConfigParser interpolation treats "%" specially (URL-encoded passwords).
    config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    return config


@pytest.fixture(scope="session")
def test_database_url() -> str:
    if not TEST_DATABASE_URL:
        pytest.fail("FINURA_TEST_DATABASE_URL must be set when FINURA_REQUIRE_INTEGRATION=1")
    database = make_url(TEST_DATABASE_URL).database or ""
    if not database.endswith("_test"):
        pytest.fail(f"refusing to run destructive tests against database {database!r}")
    return TEST_DATABASE_URL


@pytest.fixture(scope="session")
def engine(test_database_url: str) -> Iterator[Engine]:
    config = _alembic_config(test_database_url)
    # Rebuilding from base proves the full migration chain (and its downgrade) works.
    command.downgrade(config, "base")
    command.upgrade(config, "head")
    engine = create_engine(test_database_url)
    yield engine
    engine.dispose()


@pytest.fixture
def db_session(engine: Engine) -> Iterator[Session]:
    """A session whose work is rolled back after the test, including inner commits."""
    connection = engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


@pytest.fixture
def seeded_session(db_session: Session) -> Session:
    seed_reference_data(db_session)
    return db_session


@pytest.fixture
def storage_dir(tmp_path: Path) -> Path:
    return tmp_path / "documents"


@pytest.fixture
def unit_settings(storage_dir: Path) -> Settings:
    """Settings for tests that need no database."""
    return Settings(
        _env_file=None,
        environment=Environment.TEST,
        log_level="WARNING",
        document_storage_dir=storage_dir,
        ocr_enabled=False,
        extraction_timeout_seconds=60,
        operator_name="operator",
        # Tests of manual review expect nothing to be approved on ingestion;
        # tests of the corroboration policy turn it on.
        auto_approval_enabled=False,
        # Never the owner's market database or Gemini key, even when .env is
        # loaded into the environment.
        market_database_url=None,
        market_database_ca=None,
        llm_provider=LlmProvider.OLLAMA,
        gemini_api_key=None,
    )


@pytest.fixture
def test_settings(test_database_url: str, unit_settings: Settings) -> Settings:
    return unit_settings.model_copy(update={"database_url": SecretStr(test_database_url)})


@pytest.fixture
def job_sessions(db_session: Session) -> Callable[[], AbstractContextManager[Session]]:
    """Session factory for ingestion jobs that stays inside the test transaction."""

    @contextmanager
    def scope() -> Iterator[Session]:
        with db_session.begin_nested():
            yield db_session

    return scope


@pytest.fixture
def client(
    seeded_session: Session,
    test_settings: Settings,
    job_sessions: Callable[[], AbstractContextManager[Session]],
) -> Iterator[TestClient]:
    app = create_app(test_settings)

    def _session_override() -> Iterator[Session]:
        yield seeded_session
        seeded_session.flush()

    app.dependency_overrides[get_session] = _session_override
    app.dependency_overrides[get_job_session_factory] = lambda: job_sessions
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client
