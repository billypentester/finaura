import uuid
from datetime import date

from pydantic import BaseModel

from finura.reports.market_database import ResultAnnouncement
from finura.reports.service import FetchOutcome


class AnnouncementRead(BaseModel):
    reference: str
    """PSX's announcement number."""
    title: str
    posted_on: date
    period_end: date | None
    pdf_url: str

    @classmethod
    def from_announcement(cls, announcement: ResultAnnouncement) -> "AnnouncementRead":
        return cls(
            reference=announcement.reference,
            title=announcement.title,
            posted_on=announcement.posted_on,
            period_end=announcement.period_end,
            pdf_url=announcement.pdf_url,
        )


class ReportRead(BaseModel):
    announcement: AnnouncementRead
    document_id: uuid.UUID | None
    """The registered document holding this report; null when it is not stored yet."""


class ReportList(BaseModel):
    symbol: str
    source: str
    """Where the announcements were listed: the owner's market database (third-party)."""
    items: list[ReportRead]


class FetchedReportRead(BaseModel):
    announcement: AnnouncementRead
    outcome: FetchOutcome
    document_id: uuid.UUID | None
    job_id: uuid.UUID | None
    """The queued extraction; poll ``/ingestion-jobs/{id}``."""
    message: str | None


class FetchResult(BaseModel):
    symbol: str
    items: list[FetchedReportRead]
    """One per report that was not stored yet; empty when everything is stored."""
