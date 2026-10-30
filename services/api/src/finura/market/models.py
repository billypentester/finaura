import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, Numeric, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from finura.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class MarketPrice(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One trading day's price for a company from one source.

    ``is_final`` is false for the current trading day, whose price may be
    intraday; such a row is updated by later fetches. A final row is never
    overwritten: a different value from a later fetch is reported as a revision.
    """

    __tablename__ = "market_prices"

    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id"), index=True)
    source_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sources.id"), index=True)
    trade_date: Mapped[date]
    price: Mapped[Decimal] = mapped_column(Numeric)
    currency: Mapped[str] = mapped_column(String(3))
    volume: Mapped[int | None] = mapped_column(BigInteger)
    market_cap: Mapped[Decimal | None] = mapped_column(Numeric)
    is_final: Mapped[bool]
    retrieved_at: Mapped[datetime]
    source_url: Mapped[str] = mapped_column(String(2048))
    raw: Mapped[dict[str, Any]] = mapped_column(JSONB)

    __table_args__ = (
        UniqueConstraint("company_id", "source_id", "trade_date", name="uq_market_prices_day"),
        CheckConstraint("price > 0", name="price_positive"),
        CheckConstraint("volume IS NULL OR volume >= 0", name="volume_non_negative"),
        CheckConstraint("market_cap IS NULL OR market_cap > 0", name="market_cap_positive"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="currency_iso"),
    )
