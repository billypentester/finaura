import uuid
from datetime import date, datetime
from enum import StrEnum

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from finura.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, enum_column_type
from finura.evidence.enums import EvidenceStatus


class DocumentType(StrEnum):
    ANNUAL_REPORT = "annual_report"
    HALF_YEAR_REPORT = "half_year_report"
    QUARTERLY_REPORT = "quarterly_report"
    FINANCIAL_RESULTS_ANNOUNCEMENT = "financial_results_announcement"
    CORPORATE_ANNOUNCEMENT = "corporate_announcement"
    MARKET_DATA_SNAPSHOT = "market_data_snapshot"
    MACRO_PUBLICATION = "macro_publication"
    OTHER = "other"


class DocumentOrigin(StrEnum):
    """How the document entered Finura. Fixtures are never presented as live data."""

    RETRIEVED = "retrieved"
    UPLOADED = "uploaded"
    FIXTURE = "fixture"


class SourceDocument(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """An original, immutable document stored as evidence.

    The SHA-256 of the exact bytes is unique, which makes ingestion idempotent:
    re-ingesting the same file resolves to the existing record.
    """

    __tablename__ = "source_documents"

    source_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sources.id"), index=True)
    company_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("companies.id"), index=True)
    document_type: Mapped[DocumentType] = mapped_column(
        enum_column_type(DocumentType, "document_type")
    )
    origin: Mapped[DocumentOrigin] = mapped_column(
        enum_column_type(DocumentOrigin, "document_origin")
    )
    title: Mapped[str] = mapped_column(String(512))
    source_url: Mapped[str | None] = mapped_column(String(2048))
    original_filename: Mapped[str | None] = mapped_column(String(512))
    content_sha256: Mapped[str] = mapped_column(String(64), unique=True)
    storage_key: Mapped[str] = mapped_column(String(1024))
    media_type: Mapped[str] = mapped_column(String(128))
    byte_size: Mapped[int] = mapped_column(BigInteger)
    publication_date: Mapped[date | None]
    reporting_period_end: Mapped[date | None]
    retrieved_at: Mapped[datetime]
    evidence_status: Mapped[EvidenceStatus] = mapped_column(
        enum_column_type(EvidenceStatus, "document_evidence_status")
    )
    # Terms the registrant stated apply to this copy; NULL means not stated.
    usage_restrictions: Mapped[str | None] = mapped_column(Text)
    registered_by: Mapped[str | None] = mapped_column(String(128))
    page_count: Mapped[int | None]

    __table_args__ = (
        CheckConstraint("content_sha256 ~ '^[0-9a-f]{64}$'", name="sha256_hex"),
        CheckConstraint("byte_size > 0", name="byte_size_positive"),
        CheckConstraint("page_count IS NULL OR page_count >= 1", name="page_count_positive"),
        CheckConstraint(
            "origin <> 'retrieved' OR source_url IS NOT NULL", name="retrieved_has_source_url"
        ),
        CheckConstraint(
            "origin <> 'uploaded' OR original_filename IS NOT NULL",
            name="uploaded_has_filename",
        ),
    )
