from datetime import date
from decimal import Decimal

from pydantic import AwareDatetime, BaseModel, ConfigDict


class PriceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    trade_date: date
    price: Decimal
    currency: str
    volume: int | None
    market_cap: Decimal | None
    is_final: bool
    retrieved_at: AwareDatetime
    source_url: str


class PriceList(BaseModel):
    symbol: str
    source: str
    attribution: str | None
    items: list[PriceRead]


class RevisionRead(BaseModel):
    trade_date: date
    stored: Decimal
    reported: Decimal


class RefreshRead(BaseModel):
    symbol: str
    source_url: str
    retrieved_at: AwareDatetime
    received: int
    inserted: int
    updated_provisional: int
    unchanged: int
    revisions: list[RevisionRead]
