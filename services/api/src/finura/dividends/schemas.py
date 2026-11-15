from datetime import date
from decimal import Decimal

from pydantic import AwareDatetime, BaseModel

from finura.dividends.quality import DividendIssue, is_year_only
from finura.dividends.service import AssessedDividend


class DividendRead(BaseModel):
    ex_date: date | None
    """Null when the source's date is a year-only placeholder (see ``year``)."""
    year: int
    dividend_per_share: Decimal
    face_value: Decimal
    payout_percent: Decimal
    currency: str
    issues: list[DividendIssue]
    source_reference: str
    retrieved_at: AwareDatetime

    @classmethod
    def from_assessed(cls, assessed: AssessedDividend) -> "DividendRead":
        event = assessed.event
        return cls(
            ex_date=None if is_year_only(event.ex_date) else event.ex_date,
            year=event.ex_date.year,
            dividend_per_share=event.dividend_per_share,
            face_value=event.face_value,
            payout_percent=event.payout_percent,
            currency=event.currency,
            issues=list(assessed.issues),
            source_reference=event.source_reference,
            retrieved_at=event.retrieved_at,
        )


class DividendList(BaseModel):
    symbol: str
    source: str
    attribution: str | None
    third_party: bool
    """Always true for now: no dividend is a verified fact yet."""
    items: list[DividendRead]
    """Newest ex-date first."""


class DividendRevisionRead(BaseModel):
    reference: str
    ex_date: date
    stored: Decimal
    reported: Decimal


class DividendRefreshRead(BaseModel):
    symbol: str
    retrieved_at: AwareDatetime
    received: int
    inserted: int
    unchanged: int
    revisions: list[DividendRevisionRead]
    """Stored events the source now reports differently; not applied."""
    no_longer_listed: int
