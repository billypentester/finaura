import uuid
from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import CheckConstraint, ForeignKey, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from finura.db.base import (
    Base,
    CreatedAtMixin,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
    enum_column_type,
)


class IdentityVerificationStatus(StrEnum):
    """Whether the company identity was confirmed against an official source."""

    VERIFIED = "verified"
    PROVISIONAL = "provisional"


class ListingStatus(StrEnum):
    LISTED = "listed"
    SUSPENDED = "suspended"
    DELISTED = "delisted"


class Sector(Base, CreatedAtMixin):
    __tablename__ = "sectors"

    code: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(128))

    __table_args__ = (CheckConstraint("code = upper(code)", name="code_uppercase"),)


class Company(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "companies"

    symbol: Mapped[str] = mapped_column(String(16), unique=True)
    name: Mapped[str] = mapped_column(String(256))
    sector_code: Mapped[str] = mapped_column(ForeignKey("sectors.code"), index=True)
    listing_status: Mapped[ListingStatus] = mapped_column(
        enum_column_type(ListingStatus, "listing_status")
    )
    fiscal_year_end_month: Mapped[int]
    reporting_currency: Mapped[str] = mapped_column(String(3))
    website: Mapped[str | None] = mapped_column(String(512))
    face_value: Mapped[Decimal | None] = mapped_column(Numeric)
    """Par value per share, as the PSX company page states it; shares in issue are
    share capital divided by it."""

    identity_status: Mapped[IdentityVerificationStatus] = mapped_column(
        enum_column_type(IdentityVerificationStatus, "identity_status")
    )
    identity_source_url: Mapped[str | None] = mapped_column(String(1024))
    identity_verified_at: Mapped[datetime | None]

    sector: Mapped[Sector] = relationship(lazy="joined")
    aliases: Mapped[list["CompanyAlias"]] = relationship(
        back_populates="company", cascade="all, delete-orphan", lazy="selectin"
    )

    __table_args__ = (
        CheckConstraint("symbol = upper(symbol) AND length(symbol) > 0", name="symbol_uppercase"),
        CheckConstraint(
            "fiscal_year_end_month BETWEEN 1 AND 12", name="fiscal_year_end_month_range"
        ),
        CheckConstraint("reporting_currency ~ '^[A-Z]{3}$'", name="reporting_currency_iso"),
        CheckConstraint("face_value IS NULL OR face_value > 0", name="face_value_positive"),
        CheckConstraint(
            "identity_status <> 'verified' "
            "OR (identity_source_url IS NOT NULL AND identity_verified_at IS NOT NULL)",
            name="verified_identity_has_provenance",
        ),
    )


class CompanyAlias(Base, UUIDPrimaryKeyMixin, CreatedAtMixin):
    """Alternative names used to resolve free-text queries (stored normalized)."""

    __tablename__ = "company_aliases"

    company_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), index=True
    )
    alias: Mapped[str] = mapped_column(String(256), unique=True)

    company: Mapped[Company] = relationship(back_populates="aliases")

    __table_args__ = (CheckConstraint("alias = lower(alias)", name="alias_normalized"),)
