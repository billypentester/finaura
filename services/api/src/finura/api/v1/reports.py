"""Results reports announced on PSX: which are stored, and fetching the rest."""

from fastapi import APIRouter, BackgroundTasks

from finura.api.deps import ActorDep, JobSessionFactoryDep, SessionDep, SettingsDep
from finura.api.errors import ErrorResponse
from finura.companies.service import get_company_by_symbol
from finura.ingestion import service as ingestion
from finura.reports import service
from finura.reports.market_database import company_result_announcements
from finura.reports.schemas import (
    AnnouncementRead,
    FetchedReportRead,
    FetchResult,
    ReportList,
    ReportRead,
)

router = APIRouter(prefix="/companies/{symbol}/reports", tags=["reports"])

_ERRORS: dict[int | str, dict[str, object]] = {
    code: {"model": ErrorResponse} for code in (404, 502)
}
MARKET_DATABASE = "owner market database (Sarmaaya-sourced)"


@router.get("", response_model=ReportList, responses=_ERRORS)
def list_reports(session: SessionDep, settings: SettingsDep, symbol: str) -> ReportList:
    """Results announcements with a PDF, oldest first, and the document holding each."""
    company = get_company_by_symbol(session, symbol)
    announcements = company_result_announcements(settings, company.symbol)
    return ReportList(
        symbol=company.symbol,
        source=MARKET_DATABASE,
        items=[
            ReportRead(
                announcement=AnnouncementRead.from_announcement(found.announcement),
                document_id=found.document_id,
            )
            for found in service.discover(session, company.symbol, announcements)
        ],
    )


@router.post("/fetch", response_model=FetchResult, responses=_ERRORS)
def fetch_reports(
    session: SessionDep,
    settings: SettingsDep,
    actor: ActorDep,
    background: BackgroundTasks,
    session_factory: JobSessionFactoryDep,
    symbol: str,
) -> FetchResult:
    """Download and register every report not stored yet, and queue its extraction.

    Scanned reports need OCR (``FINURA_OCR_ENABLED``); without it their pages
    are reported as unread.
    """
    company = get_company_by_symbol(session, symbol)
    fetched = service.fetch_new(
        session_factory,
        company.symbol,
        company_result_announcements(settings, company.symbol),
        settings=settings,
        actor=actor,
    )
    for report in fetched:
        if report.job_id is not None:
            background.add_task(
                ingestion.run_job, session_factory, report.job_id, settings=settings
            )
    return FetchResult(
        symbol=company.symbol,
        items=[
            FetchedReportRead(
                announcement=AnnouncementRead.from_announcement(report.announcement),
                outcome=report.outcome,
                document_id=report.document_id,
                job_id=report.job_id,
                message=report.message,
            )
            for report in fetched
        ],
    )
