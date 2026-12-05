"""Environment-based application configuration.

All settings are read from environment variables prefixed with ``FINURA_`` (or a
local ``.env`` file in development). Secrets are typed as ``SecretStr`` so they
are never rendered in logs or reprs.
"""

from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from pydantic import Field, PostgresDsn, SecretStr, StringConstraints, TypeAdapter
from pydantic_settings import BaseSettings, SettingsConfigDict

from finura.core.errors import ConfigurationError

_POSTGRES_DSN = TypeAdapter(PostgresDsn)


class Environment(StrEnum):
    DEVELOPMENT = "development"
    TEST = "test"
    PRODUCTION = "production"


class LlmProvider(StrEnum):
    OLLAMA = "ollama"
    GEMINI = "gemini"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="FINURA_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    environment: Environment = Environment.DEVELOPMENT
    log_level: str = "INFO"

    # Optional so commands that never touch the database (e.g. OpenAPI export)
    # run without credentials; anything that needs it calls validated_database_url().
    database_url: SecretStr | None = Field(
        default=None,
        description="SQLAlchemy URL, e.g. postgresql+psycopg://user:pass@host:5432/finura",
    )
    database_pool_size: int = Field(default=5, ge=1, le=50)
    database_statement_timeout_ms: int = Field(default=15_000, ge=100)

    # Browsers treat localhost and 127.0.0.1 as different origins; allow both for local use.
    cors_allowed_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:3000", "http://127.0.0.1:3000"]
    )

    # Finura is a single-user local tool with no authentication: API and review
    # decisions are recorded as made by this operator (see operator_actor).
    operator_name: Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9_.-]{0,63}$")] = (
        "owner"
    )

    # Document ingestion.
    document_storage_dir: Path | None = Field(
        default=None, description="Directory for content-addressed original documents"
    )
    max_upload_bytes: int = Field(default=50 * 1024 * 1024, ge=1024)
    max_pdf_pages: int = Field(default=600, ge=1)
    extraction_timeout_seconds: int = Field(default=300, ge=1)
    extraction_memory_limit_mb: int = Field(default=2048, ge=256)

    # Batch review: a preview must be confirmed within this time, and is capped in size.
    review_batch_ttl_minutes: int = Field(default=30, ge=1, le=24 * 60)
    review_batch_max_items: int = Field(default=200, ge=1, le=1000)
    # Approve values another official document corroborates after each ingestion
    # (policy in ingestion/auto_approval.py).
    auto_approval_enabled: bool = True

    # OCR is optional: digitally generated PDFs never need it.
    ocr_enabled: bool = False
    tesseract_command: str = "tesseract"
    ocr_language: str = "eng"

    # Market prices (sources/sarmaaya.py).
    sarmaaya_base_url: str = "https://beta-restapi.sarmaaya.pk"
    market_data_timeout_seconds: float = Field(default=15.0, gt=0, le=120)
    market_data_retries: int = Field(default=2, ge=0, le=5)
    # Third-party fundamentals (corroboration, and a labelled fallback).
    scstrade_base_url: str = "https://www.scstrade.com"
    stockanalysis_base_url: str = "https://stockanalysis.com"
    # pyPSX market data needs a key pair; a free paper-trading key (PK_...) is enough.
    pypsx_base_url: str = "https://paper-api.pypsx.com"
    pypsx_key_id: str | None = None
    pypsx_secret_key: SecretStr | None = None
    external_data_timeout_seconds: float = Field(default=30.0, gt=0, le=120)
    external_data_retries: int = Field(default=2, ge=0, le=5)

    # The owner's market database (read-only; reports/market_database.py): result
    # announcements with links to the PSX PDFs. TLS is verified against this CA.
    market_database_url: SecretStr | None = Field(
        default=None, description="e.g. mysql://finura_ro:pass@host:port/market"
    )
    market_database_ca: Path | None = None
    market_database_timeout_seconds: int = Field(default=20, ge=1, le=120)
    # Report PDFs are only downloaded from here, whatever link the database holds.
    psx_documents_url_prefix: str = "https://dps.psx.com.pk/download/document/"
    # PSX's financials site: older filings (reports/psx_financials.py).
    psx_financials_base_url: str = "https://financials.psx.com.pk"
    report_download_timeout_seconds: float = Field(default=60.0, gt=0, le=600)

    # The AI analyst (chat/, llm/): a model explains the brief, either local
    # (Ollama) or Google's Gemini API. Answers are streamed. The timeout is the
    # longest wait for the model's next chunk (longest while it reads the
    # prompt); it stays under the 300 seconds Node's fetch waits between chunks
    # in the web proxy.
    llm_provider: LlmProvider = LlmProvider.OLLAMA
    llm_timeout_seconds: float = Field(default=270.0, gt=0, le=280)
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen3:4b"
    llm_context_tokens: int = Field(default=8192, ge=2048, le=131_072)
    llm_max_tokens: int = Field(
        default=2048, ge=128, le=16_384, description="Ollama: including any reasoning"
    )
    gemini_base_url: str = "https://generativelanguage.googleapis.com"
    gemini_api_key: SecretStr | None = None
    gemini_model: str = "gemini-3.1-flash-lite"
    gemini_max_tokens: int = Field(
        default=8192, ge=256, le=65_536, description="Gemini: including its thinking"
    )
    # Longest wait for Gemini's next chunk; a stall before the first is retried once.
    gemini_timeout_seconds: float = Field(default=90.0, gt=0, le=135)

    @property
    def is_production(self) -> bool:
        return self.environment is Environment.PRODUCTION

    @property
    def operator_actor(self) -> str:
        """Identifier recorded in audit trails for API and review decisions."""
        return f"api:{self.operator_name}"

    def validated_database_url(self) -> str:
        """Return the database URL after checking it is a PostgreSQL DSN."""
        if self.database_url is None:
            raise ConfigurationError("FINURA_DATABASE_URL is not set")
        raw = self.database_url.get_secret_value()
        _POSTGRES_DSN.validate_python(raw)
        return raw

    def validated_market_database(self) -> tuple[str, Path]:
        """Return the market database URL and its CA file; both are required."""
        url = self.market_database_url.get_secret_value() if self.market_database_url else ""
        if not url:
            raise ConfigurationError("FINURA_MARKET_DATABASE_URL is not set")
        if self.market_database_ca is None or not self.market_database_ca.is_file():
            raise ConfigurationError(
                "FINURA_MARKET_DATABASE_CA must name the database's CA certificate file"
            )
        return url, self.market_database_ca

    def validated_storage_dir(self) -> Path:
        """Return the document storage directory, creating it if needed."""
        if self.document_storage_dir is None:
            raise ConfigurationError("FINURA_DOCUMENT_STORAGE_DIR is not set")
        self.document_storage_dir.mkdir(parents=True, exist_ok=True)
        return self.document_storage_dir


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
