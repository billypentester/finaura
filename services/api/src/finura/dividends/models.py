import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import CheckConstraint, ForeignKey, Numeric, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from finura.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class DividendEvent(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A cash dividend as a third-party source lists it, kept apart from facts.

    Stored exactly as reported: quality issues (placeholder dates, payouts that
    don't match the face value, likely duplicates) are worked out when the
    events are read (``dividends.quality``), so they never go stale. A stored
    event is never overwritten; a later, different value is reported as a
    revision.
    """

    __tablename__ = "dividend_events"

    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id"), index=True)
    source_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sources.id"), index=True)
    source_reference: Mapped[str] = mapped_column(String(191))
    """The source's own id for the event."""
    ex_date: Mapped[date]
    """As reported, even when it is a placeholder."""
    dividend_per_share: Mapped[Decimal] = mapped_column(Numeric)
    face_value: Mapped[Decimal] = mapped_column(Numeric)
    payout_percent: Mapped[Decimal] = mapped_column(Numeric)
    """Of face value, as reported."""
    currency: Mapped[str] = mapped_column(String(3))
    source_updated_at: Mapped[datetime | None]
    retrieved_at: Mapped[datetime]
    raw: Mapped[dict[str, Any]] = mapped_column(JSONB)

    __table_args__ = (
        UniqueConstraint(
            "company_id", "source_id", "source_reference", name="uq_dividend_events_reference"
        ),
        CheckConstraint("dividend_per_share > 0", name="dividend_positive"),
        CheckConstraint("face_value > 0", name="face_value_positive"),
        CheckConstraint("payout_percent > 0", name="payout_positive"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="currency_iso"),
    )
