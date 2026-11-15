from enum import StrEnum

from sqlalchemy import ARRAY, CheckConstraint, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from finura.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, enum_column_type


class SourceCategory(StrEnum):
    COMPANY_DISCLOSURE = "company_disclosure"
    MARKET_DATA = "market_data"
    MACROECONOMIC = "macroeconomic"
    INDUSTRY = "industry"
    MANUAL_UPLOAD = "manual_upload"
    TEST_FIXTURE = "test_fixture"


class AccessMethod(StrEnum):
    HTTP_DOCUMENT = "http_document"
    HTTP_HTML = "http_html"
    OFFICIAL_API = "official_api"
    PUBLIC_API = "public_api"
    """An unofficial, unauthenticated endpoint published by a third party."""
    DATABASE = "database"
    """Read-only SQL access to a database someone else maintains."""
    MANUAL_UPLOAD = "manual_upload"
    FIXTURE_FILE = "fixture_file"


class AccessPolicy(StrEnum):
    """Outcome of reviewing a source's terms. Only ``permitted`` sources may be retrieved."""

    PERMITTED = "permitted"
    RESTRICTED = "restricted"
    PROHIBITED = "prohibited"
    UNDER_REVIEW = "under_review"


class Source(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A registered evidence source and the terms that govern its use."""

    __tablename__ = "sources"

    code: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(256))
    provider: Mapped[str] = mapped_column(String(256))
    category: Mapped[SourceCategory] = mapped_column(
        enum_column_type(SourceCategory, "source_category")
    )
    access_method: Mapped[AccessMethod] = mapped_column(
        enum_column_type(AccessMethod, "access_method")
    )
    access_policy: Mapped[AccessPolicy] = mapped_column(
        enum_column_type(AccessPolicy, "access_policy")
    )
    base_url: Mapped[str | None] = mapped_column(String(1024))
    terms_url: Mapped[str | None] = mapped_column(String(1024))
    terms_summary: Mapped[str] = mapped_column(Text)
    attribution: Mapped[str | None] = mapped_column(Text)
    supported_data_types: Mapped[list[str]] = mapped_column(ARRAY(String(64)))

    __table_args__ = (
        CheckConstraint("code ~ '^[a-z][a-z0-9_]*$'", name="code_format"),
        CheckConstraint(
            "access_method NOT IN ('http_document', 'http_html', 'official_api', 'public_api') "
            "OR base_url IS NOT NULL",
            name="remote_source_has_base_url",
        ),
    )
