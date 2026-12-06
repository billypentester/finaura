import uuid
from collections.abc import Sequence
from datetime import date
from pathlib import PurePath
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, File, Form, Path, Query, UploadFile, status
from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from finura.api.deps import ActorDep, JobSessionFactoryDep, SessionDep, SettingsDep
from finura.api.errors import ErrorResponse
from finura.api.v1.ingestion import job_read
from finura.companies.service import get_company_by_symbol
from finura.core.errors import NotFoundError, PayloadTooLargeError
from finura.evidence.models import DocumentType, SourceDocument
from finura.ingestion import service
from finura.ingestion.models import SUCCESSFUL_JOB_STATUSES, DocumentPage, IngestionJob
from finura.ingestion.schemas import (
    CandidateCounts,
    DocumentList,
    DocumentRead,
    ExtractionSummary,
    JobRead,
    PageRead,
)
from finura.ingestion.storage import StoredFileTooLargeError

router = APIRouter(prefix="/documents", tags=["documents"])

_ERRORS: dict[int | str, dict[str, object]] = {
    code: {"model": ErrorResponse} for code in (403, 404, 409, 413, 415)
}

OptionalText = Annotated[str | None, Form(max_length=2000)]


def document_reads(session: Session, documents: Sequence[SourceDocument]) -> list[DocumentRead]:
    """Documents with their latest extraction (two queries for any number of documents)."""
    jobs = service.latest_jobs(session, [d.id for d in documents])
    counts = service.candidate_counts_by_job(session, [job.id for job in jobs.values()])
    reads = []
    for document in documents:
        job = jobs.get(document.id)
        summary = (
            ExtractionSummary(
                job_id=job.id,
                status=job.status,
                created_at=job.created_at,
                finished_at=job.finished_at,
                candidate_count=job.candidate_count,
                candidates=CandidateCounts(
                    **{status.value: n for status, n in counts[job.id].items()}
                ),
            )
            if job
            else None
        )
        reads.append(
            DocumentRead.model_validate(document).model_copy(update={"latest_extraction": summary})
        )
    return reads


@router.post(
    "",
    response_model=DocumentRead,
    status_code=status.HTTP_201_CREATED,
    responses=_ERRORS,
)
def register_document(
    session: SessionDep,
    settings: SettingsDep,
    actor: ActorDep,
    file: Annotated[UploadFile, File(description="The original PDF, unmodified")],
    company_symbol: Annotated[str, Form(min_length=1, max_length=16)],
    document_type: Annotated[DocumentType, Form()],
    title: Annotated[str, Form(min_length=1, max_length=512)],
    source_code: Annotated[str, Form(max_length=64)] = "manual_upload",
    source_url: Annotated[str | None, Form(max_length=2048)] = None,
    publication_date: Annotated[date | None, Form()] = None,
    reporting_period_end: Annotated[date | None, Form()] = None,
    usage_restrictions: OptionalText = None,
) -> DocumentRead:
    """Register an original PDF with its provenance. Unknown fields stay empty."""
    store = service.document_store(settings)
    try:
        staged = store.stage(file.file, max_bytes=settings.max_upload_bytes)
    except StoredFileTooLargeError as exc:
        raise PayloadTooLargeError(f"the file exceeds {exc.limit} bytes") from exc
    filename = PurePath(file.filename or "document.pdf").name[:512]
    document = service.register_document(
        session,
        store,
        staged,
        service.DocumentRegistration(
            company_symbol=company_symbol,
            document_type=document_type,
            title=title,
            original_filename=filename,
            source_code=source_code,
            source_url=source_url,
            publication_date=publication_date,
            reporting_period_end=reporting_period_end,
            usage_restrictions=usage_restrictions,
        ),
        actor=actor,
        settings=settings,
    )
    return document_reads(session, [document])[0]


@router.get("", response_model=DocumentList, responses=_ERRORS)
def list_documents(
    session: SessionDep,
    company: Annotated[str | None, Query(max_length=16, description="Company symbol")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> DocumentList:
    statement = select(SourceDocument)
    if company:
        statement = statement.where(
            SourceDocument.company_id == get_company_by_symbol(session, company).id
        )
    total = session.scalar(select(func.count()).select_from(statement.subquery())) or 0
    documents = session.scalars(
        statement.order_by(desc(SourceDocument.created_at)).limit(limit).offset(offset)
    ).all()
    return DocumentList(
        items=document_reads(session, documents),
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{document_id}", response_model=DocumentRead, responses=_ERRORS)
def get_document(session: SessionDep, document_id: uuid.UUID) -> DocumentRead:
    return document_reads(session, [service.get_document(session, document_id)])[0]


@router.get("/{document_id}/pages/{page_number}", response_model=PageRead, responses=_ERRORS)
def get_page(
    session: SessionDep,
    document_id: uuid.UUID,
    page_number: Annotated[int, Path(ge=1)],
    job_id: Annotated[
        uuid.UUID | None, Query(description="Defaults to the latest successful job")
    ] = None,
) -> PageRead:
    """The original text of a page, as read by an ingestion job."""
    if job_id is None:
        job_id = session.scalar(
            select(IngestionJob.id)
            .where(
                IngestionJob.document_id == document_id,
                IngestionJob.status.in_(SUCCESSFUL_JOB_STATUSES),
            )
            .order_by(desc(IngestionJob.finished_at))
            .limit(1)
        )
    page = session.scalar(
        select(DocumentPage).where(
            DocumentPage.document_id == document_id,
            DocumentPage.job_id == job_id,
            DocumentPage.page_number == page_number,
        )
    )
    if page is None:
        raise NotFoundError("page not found", context={"document_id": str(document_id)})
    return PageRead.model_validate(page)


@router.get("/{document_id}/ingestion-jobs", response_model=list[JobRead], responses=_ERRORS)
def list_jobs(session: SessionDep, document_id: uuid.UUID) -> list[JobRead]:
    """Every extraction of the document, newest first."""
    service.get_document(session, document_id)
    jobs = session.scalars(
        select(IngestionJob)
        .where(IngestionJob.document_id == document_id)
        .order_by(desc(IngestionJob.created_at))
    ).all()
    counts = service.candidate_counts_by_job(session, [job.id for job in jobs])
    return [job_read(session, job, counts[job.id]) for job in jobs]


@router.post(
    "/{document_id}/ingestion-jobs",
    response_model=JobRead,
    status_code=status.HTTP_202_ACCEPTED,
    responses=_ERRORS,
)
def start_ingestion(
    session: SessionDep,
    settings: SettingsDep,
    actor: ActorDep,
    background: BackgroundTasks,
    session_factory: JobSessionFactoryDep,
    document_id: uuid.UUID,
    reextract: Annotated[
        bool,
        Query(
            description="Extract an already-extracted document again; undecided "
            "candidates of earlier jobs are superseded"
        ),
    ] = False,
) -> JobRead:
    """Queue extraction of a registered document; poll the job for its status."""
    job = service.create_job(
        session, document_id, actor=actor, settings=settings, reextract=reextract
    )
    session.commit()  # the job must be visible before the background task starts
    background.add_task(service.run_job, session_factory, job.id, settings=settings)
    return job_read(session, job)
