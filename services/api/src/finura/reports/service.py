"""Finding and fetching companies' financial-results reports.

Announcements (with links to the PSX PDFs) come from the owner's market
database. A report counts as already stored when a document with the same link,
or the same company and period end, is registered: the PSX copy of a report the
owner uploaded is the same evidence, not a second, independent source, even
when its bytes differ.
"""

import io
import logging
import uuid
from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from enum import StrEnum

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from finura.companies.service import get_company_by_symbol
from finura.core.config import Settings
from finura.core.errors import FinuraError, UpstreamError
from finura.evidence.models import DocumentType, SourceDocument
from finura.ingestion import service as ingestion
from finura.ingestion.storage import DocumentStore, StoredFileTooLargeError
from finura.reports.market_database import ResultAnnouncement
from finura.sources import http

logger = logging.getLogger(__name__)

SOURCE_CODE = "psx_announcements"
USAGE_RESTRICTIONS = (
    "PSX terms restrict automated use; retrieved at the project owner's direction "
    "(docs/source-policy.md)"
)

SessionFactory = Callable[[], AbstractContextManager[Session]]


class ReportDownloadError(UpstreamError):
    code = "report_download_failed"


@dataclass(frozen=True)
class DiscoveredReport:
    announcement: ResultAnnouncement
    document_id: uuid.UUID | None
    """The registered document holding this report, if any."""


def discover(
    session: Session, symbol: str, announcements: Sequence[ResultAnnouncement]
) -> list[DiscoveredReport]:
    """Each announcement with the document that already holds its report, if any."""
    company = get_company_by_symbol(session, symbol)
    by_url: dict[str, uuid.UUID] = {}
    by_period: dict[object, uuid.UUID] = {}
    for document_id, source_url, period_end in session.execute(
        select(SourceDocument.id, SourceDocument.source_url, SourceDocument.reporting_period_end)
        .where(SourceDocument.company_id == company.id)
        .order_by(SourceDocument.created_at)
    ):
        if source_url:
            by_url.setdefault(source_url, document_id)
        if period_end:
            by_period.setdefault(period_end, document_id)
    return [
        DiscoveredReport(
            announcement,
            by_url.get(announcement.pdf_url)
            or (by_period.get(announcement.period_end) if announcement.period_end else None),
        )
        for announcement in announcements
    ]


class FetchOutcome(StrEnum):
    REGISTERED = "registered"
    """Downloaded, registered and queued for extraction."""
    DUPLICATE = "duplicate"
    """The same file is already registered."""
    FAILED = "failed"


@dataclass(frozen=True)
class FetchedReport:
    announcement: ResultAnnouncement
    outcome: FetchOutcome
    document_id: uuid.UUID | None = None
    job_id: uuid.UUID | None = None
    message: str | None = None


def registration(announcement: ResultAnnouncement) -> ingestion.DocumentRegistration:
    return ingestion.DocumentRegistration(
        company_symbol=announcement.symbol,
        document_type=DocumentType.FINANCIAL_RESULTS_ANNOUNCEMENT,
        title=f"{announcement.symbol} {announcement.title} "
        f"(PSX announcement {announcement.reference})"[:512],
        original_filename=announcement.pdf_url.rsplit("/", 1)[-1][:512],
        source_code=SOURCE_CODE,
        source_url=announcement.pdf_url,
        publication_date=announcement.posted_on,
        reporting_period_end=announcement.period_end,
        usage_restrictions=USAGE_RESTRICTIONS,
    )


def fetch_new(
    session_factory: SessionFactory,
    symbol: str,
    announcements: Sequence[ResultAnnouncement],
    *,
    settings: Settings,
    actor: str,
    transport: httpx.BaseTransport | None = None,
) -> list[FetchedReport]:
    """Download, register and queue extraction of every report not stored yet.

    Each report is registered in its own transaction, so one failure does not
    undo the others. The caller runs the queued jobs.
    """
    with session_factory() as session:
        new = [
            found.announcement
            for found in discover(session, symbol, announcements)
            if found.document_id is None
        ]
    store = ingestion.document_store(settings)
    return [
        _fetch(
            session_factory,
            announcement,
            store=store,
            settings=settings,
            actor=actor,
            transport=transport,
        )
        for announcement in new
    ]


def _fetch(
    session_factory: SessionFactory,
    announcement: ResultAnnouncement,
    *,
    store: DocumentStore,
    settings: Settings,
    actor: str,
    transport: httpx.BaseTransport | None,
) -> FetchedReport:
    if not announcement.pdf_url.startswith(settings.psx_documents_url_prefix):
        return FetchedReport(
            announcement,
            FetchOutcome.FAILED,
            message=f"not downloaded: the link is not under {settings.psx_documents_url_prefix}",
        )
    try:
        response = http.get(
            announcement.pdf_url,
            accept="application/pdf",
            timeout_seconds=settings.report_download_timeout_seconds,
            retries=settings.external_data_retries,
            error=ReportDownloadError,
            source_name="PSX",
            transport=transport,
        )
        staged = store.stage(io.BytesIO(response.content), max_bytes=settings.max_upload_bytes)
        with session_factory() as session:
            document = ingestion.register_document(
                session, store, staged, registration(announcement), actor=actor, settings=settings
            )
            job = ingestion.create_job(session, document.id, actor=actor, settings=settings)
            document_id, job_id = document.id, job.id
    except ingestion.DuplicateDocumentError as exc:
        return FetchedReport(
            announcement,
            FetchOutcome.DUPLICATE,
            document_id=exc.existing_id,
            message=exc.message,
        )
    except StoredFileTooLargeError as exc:
        return FetchedReport(
            announcement, FetchOutcome.FAILED, message=f"the PDF is larger than {exc.limit} bytes"
        )
    except FinuraError as exc:
        logger.info(
            "report not fetched",
            extra={"reference": announcement.reference, "code": exc.code},
        )
        return FetchedReport(announcement, FetchOutcome.FAILED, message=exc.message)
    logger.info(
        "report registered",
        extra={"reference": announcement.reference, "document_id": str(document_id)},
    )
    return FetchedReport(
        announcement, FetchOutcome.REGISTERED, document_id=document_id, job_id=job_id
    )
