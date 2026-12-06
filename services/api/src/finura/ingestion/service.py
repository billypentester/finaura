"""Document registration and ingestion jobs.

Workflow: register document -> extract -> normalize -> validate -> review ->
persist approved facts. This module covers everything up to review; see
``ingestion.review`` for the decisions.

Transaction boundaries:
- Registration stores the file and inserts the document in one transaction.
- A job is marked ``running`` and committed before extraction starts, so
  progress is visible.
- Pages, candidates and the job's final status are written in a single
  transaction; if anything fails, none of it is kept and the job is marked
  ``failed`` in a separate transaction.
"""

import logging
import uuid
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, load_only

from finura.companies.models import Company
from finura.companies.service import get_company_by_symbol, normalize_alias
from finura.core.config import Settings
from finura.core.errors import (
    ConflictError,
    InvalidDocumentError,
    NotFoundError,
    PermissionDeniedError,
    UnsupportedMediaTypeError,
)
from finura.db.base import utc_now, violated_constraint
from finura.evidence.enums import EvidenceStatus
from finura.evidence.models import DocumentOrigin, DocumentType, SourceDocument
from finura.extraction.isolation import run_isolated
from finura.extraction.pdf import count_pages, extract_document
from finura.extraction.types import (
    EXTRACTOR_VERSION,
    ExtractedDocument,
    ExtractionFailure,
    ExtractionRequest,
    OcrConfig,
    TextSource,
)
from finura.financials.enums import ExtractionMethod
from finura.financials.models import FinancialFact
from finura.ingestion import auto_approval
from finura.ingestion.conflicts import (
    UNDECIDED,
    Identity,
    apply_status,
    candidate_identity,
    refresh_conflicts,
)
from finura.ingestion.models import (
    ACTIVE_JOB_STATUSES,
    SUCCESSFUL_JOB_STATUSES,
    CandidateFact,
    CandidateReviewEvent,
    CandidateStatus,
    DocumentPage,
    IngestionJob,
    JobStatus,
    ReviewAction,
)
from finura.ingestion.storage import DocumentStore, StagedFile
from finura.normalization.normalizer import (
    NormalizedCandidate,
    document_scope_fallback,
    document_unit_fallback,
    normalize_cell,
)
from finura.normalization.subtotals import identify_subtotals
from finura.sources.models import AccessPolicy, Source, SourceCategory
from finura.validation.candidates import DocumentContext, validate_batch
from finura.validation.issues import Issue, error

logger = logging.getLogger(__name__)

SessionFactory = Callable[[], AbstractContextManager[Session]]

PDF_MAGIC = b"%PDF-"
PROBE_TIMEOUT_SECONDS = 60
SYSTEM_ACTOR = "system:ingestion"


class DuplicateDocumentError(ConflictError):
    code = "duplicate_document"

    def __init__(self, existing_id: uuid.UUID) -> None:
        super().__init__(
            f"this file is already registered as document {existing_id}",
            context={"document_id": str(existing_id)},
        )
        self.existing_id = existing_id


@dataclass(frozen=True)
class DocumentRegistration:
    """Provenance supplied by the person registering a document.

    Optional fields stay ``None`` when unknown; nothing is inferred.
    """

    company_symbol: str
    document_type: DocumentType
    title: str
    original_filename: str
    source_code: str = "manual_upload"
    source_url: str | None = None
    publication_date: date | None = None
    reporting_period_end: date | None = None
    usage_restrictions: str | None = None


_ORIGINS = {
    SourceCategory.TEST_FIXTURE: DocumentOrigin.FIXTURE,
    SourceCategory.MANUAL_UPLOAD: DocumentOrigin.UPLOADED,
}
"""Documents from any other source were retrieved by Finura."""


def document_store(settings: Settings) -> DocumentStore:
    return DocumentStore(settings.validated_storage_dir())


def _ensure_pdf(staged: StagedFile) -> None:
    with staged.path.open("rb") as handle:
        head = handle.read(1024)
    if PDF_MAGIC not in head:
        raise UnsupportedMediaTypeError("only PDF documents can be registered")


def register_document(
    session: Session,
    store: DocumentStore,
    staged: StagedFile,
    registration: DocumentRegistration,
    *,
    actor: str,
    settings: Settings,
) -> SourceDocument:
    """Register a staged file. The staged file is consumed (stored or discarded)."""
    try:
        company, source, page_count = _check_registration(session, staged, registration, settings)
    except BaseException:
        store.discard(staged)
        raise

    key = store.commit(staged)
    document = SourceDocument(
        source_id=source.id,
        company_id=company.id,
        document_type=registration.document_type,
        origin=_ORIGINS.get(source.category, DocumentOrigin.RETRIEVED),
        title=registration.title,
        source_url=registration.source_url,
        original_filename=registration.original_filename,
        content_sha256=staged.sha256,
        storage_key=key,
        media_type="application/pdf",
        byte_size=staged.byte_size,
        publication_date=registration.publication_date,
        reporting_period_end=registration.reporting_period_end,
        retrieved_at=utc_now(),
        evidence_status=EvidenceStatus.PROVISIONAL,
        usage_restrictions=registration.usage_restrictions,
        registered_by=actor,
        page_count=page_count,
    )
    try:
        with session.begin_nested():
            session.add(document)
            session.flush()
    except IntegrityError as exc:
        # Another request registered the same bytes concurrently.
        if violated_constraint(exc) == "uq_source_documents_content_sha256":
            existing = session.scalar(
                select(SourceDocument.id).where(SourceDocument.content_sha256 == staged.sha256)
            )
            if existing is not None:
                raise DuplicateDocumentError(existing) from exc
        raise
    logger.info(
        "document registered",
        extra={"document_id": str(document.id), "pages": page_count, "actor": actor},
    )
    return document


def _check_registration(
    session: Session,
    staged: StagedFile,
    registration: DocumentRegistration,
    settings: Settings,
) -> tuple[Company, Source, int]:
    company = get_company_by_symbol(session, registration.company_symbol)
    source = session.scalar(select(Source).where(Source.code == registration.source_code))
    if source is None:
        raise NotFoundError("source not found", context={"source": registration.source_code})
    if source.access_policy is not AccessPolicy.PERMITTED:
        raise PermissionDeniedError(
            f"documents from source '{source.code}' cannot be registered: its access "
            f"policy is {source.access_policy.value} (see docs/source-policy.md)"
        )
    _ensure_pdf(staged)
    existing = session.scalar(
        select(SourceDocument.id).where(SourceDocument.content_sha256 == staged.sha256)
    )
    if existing is not None:
        raise DuplicateDocumentError(existing)
    return company, source, _probe(staged, settings)


def _probe(staged: StagedFile, settings: Settings) -> int:
    try:
        page_count = run_isolated(
            count_pages,
            staged.path,
            timeout_seconds=PROBE_TIMEOUT_SECONDS,
            memory_limit_bytes=settings.extraction_memory_limit_mb * 1024 * 1024,
        )
    except ExtractionFailure as failure:
        raise InvalidDocumentError(failure.code, failure.message) from failure
    if page_count > settings.max_pdf_pages:
        raise InvalidDocumentError(
            "too_many_pages",
            f"the PDF has {page_count} pages; the limit is {settings.max_pdf_pages}",
        )
    return page_count


def get_document(session: Session, document_id: uuid.UUID) -> SourceDocument:
    document = session.get(SourceDocument, document_id)
    if document is None:
        raise NotFoundError("document not found", context={"document_id": str(document_id)})
    return document


def create_job(
    session: Session,
    document_id: uuid.UUID,
    *,
    actor: str,
    settings: Settings,
    reextract: bool = False,
) -> IngestionJob:
    """Queue extraction of a document.

    A document that was already extracted needs ``reextract=True`` (for example
    after an extractor or taxonomy fix). The earlier job's undecided candidates
    are superseded when the new job's results are stored, not before, so a
    failed re-extraction changes nothing. Approved facts are never touched.
    """
    document = session.scalar(
        select(SourceDocument).where(SourceDocument.id == document_id).with_for_update()
    )
    if document is None:
        raise NotFoundError("document not found", context={"document_id": str(document_id)})
    blocking_statuses = (
        ACTIVE_JOB_STATUSES if reextract else (ACTIVE_JOB_STATUSES | SUCCESSFUL_JOB_STATUSES)
    )
    blocking = session.scalar(
        select(IngestionJob)
        .where(
            IngestionJob.document_id == document_id,
            IngestionJob.status.in_(blocking_statuses),
        )
        .limit(1)
    )
    if blocking is not None:
        state = (
            "is already being processed"
            if blocking.status in ACTIVE_JOB_STATUSES
            else "has already been extracted; request re-extraction explicitly"
        )
        raise ConflictError(
            f"document {state} (job {blocking.id})", context={"job_id": str(blocking.id)}
        )
    job = IngestionJob(
        document_id=document_id,
        status=JobStatus.QUEUED,
        requested_by=actor,
        extractor_version=EXTRACTOR_VERSION,
        ocr_enabled=settings.ocr_enabled,
        candidate_count=0,
        warnings=[],
        reconciliations=[],
    )
    session.add(job)
    session.flush()
    return job


def get_job(session: Session, job_id: uuid.UUID) -> IngestionJob:
    job = session.get(IngestionJob, job_id)
    if job is None:
        raise NotFoundError("ingestion job not found", context={"job_id": str(job_id)})
    return job


def latest_jobs(session: Session, document_ids: list[uuid.UUID]) -> dict[uuid.UUID, IngestionJob]:
    """Each document's newest extraction job, for several documents in one query."""
    if not document_ids:
        return {}
    ranked = (
        select(
            IngestionJob.id,
            func.row_number()
            .over(
                partition_by=IngestionJob.document_id,
                order_by=(IngestionJob.created_at.desc(), IngestionJob.id.desc()),
            )
            .label("rank"),
        )
        .where(IngestionJob.document_id.in_(document_ids))
        .subquery()
    )
    jobs = session.scalars(
        select(IngestionJob)
        .join(ranked, IngestionJob.id == ranked.c.id)
        .where(ranked.c.rank == 1)
        # A summary needs none of the job's warnings or reconciliations.
        .options(
            load_only(
                IngestionJob.document_id,
                IngestionJob.status,
                IngestionJob.created_at,
                IngestionJob.finished_at,
                IngestionJob.candidate_count,
            )
        )
    ).all()
    return {job.document_id: job for job in jobs}


def candidate_counts(session: Session, job_id: uuid.UUID) -> dict[CandidateStatus, int]:
    return candidate_counts_by_job(session, [job_id])[job_id]


def candidate_counts_by_job(
    session: Session, job_ids: list[uuid.UUID]
) -> dict[uuid.UUID, dict[CandidateStatus, int]]:
    """Candidate counts per status for several jobs in one query."""
    counts = {job_id: dict.fromkeys(CandidateStatus, 0) for job_id in job_ids}
    if not job_ids:
        return counts
    rows = session.execute(
        select(CandidateFact.job_id, CandidateFact.status, func.count())
        .where(CandidateFact.job_id.in_(job_ids))
        .group_by(CandidateFact.job_id, CandidateFact.status)
    )
    for job_id, status, count in rows.all():
        counts[job_id][status] = count
    return counts


def run_job(
    session_factory: SessionFactory,
    job_id: uuid.UUID,
    *,
    settings: Settings,
) -> None:
    """Execute a queued job to completion. Never raises for document problems."""
    with session_factory() as session:
        job = session.scalar(
            select(IngestionJob).where(IngestionJob.id == job_id).with_for_update()
        )
        if job is None or job.status is not JobStatus.QUEUED:
            logger.warning("job is not queued; skipping", extra={"job_id": str(job_id)})
            return
        job.status = JobStatus.RUNNING
        job.started_at = utc_now()
        document = get_document(session, job.document_id)
        request = ExtractionRequest(
            path=document_store(settings).path(document.storage_key),
            max_pages=settings.max_pdf_pages,
            ocr=(
                OcrConfig(command=settings.tesseract_command, language=settings.ocr_language)
                if job.ocr_enabled
                else None
            ),
        )

    try:
        extracted = run_isolated(
            extract_document,
            request,
            timeout_seconds=settings.extraction_timeout_seconds,
            memory_limit_bytes=settings.extraction_memory_limit_mb * 1024 * 1024,
        )
    except ExtractionFailure as failure:
        _fail(session_factory, job_id, failure.code, failure.message)
        return

    try:
        with session_factory() as session:
            _store_results(session, job_id, extracted)
    except Exception:
        logger.exception("storing extraction results failed", extra={"job_id": str(job_id)})
        _fail(
            session_factory,
            job_id,
            "processing_error",
            "The extracted data could not be processed; nothing from this run was kept.",
        )
    else:
        if settings.auto_approval_enabled:
            _auto_approve(session_factory, job_id)


def _auto_approve(session_factory: SessionFactory, job_id: uuid.UUID) -> None:
    """Run the corroboration policy for the job's company: a new report can
    corroborate its own values and older pending ones.

    The job has already succeeded; if the policy fails, every candidate simply
    stays pending (its transaction rolls back) and the failure is logged.
    """
    try:
        with session_factory() as session:
            document = get_document(session, get_job(session, job_id).document_id)
            if document.company_id is None:
                return
            result = auto_approval.run(
                session, document.company_id, triggered_by=SYSTEM_ACTOR, apply=True
            )
    except Exception:
        logger.exception("automatic approval failed", extra={"job_id": str(job_id)})
        return
    logger.info(
        "automatic approval finished",
        extra={"job_id": str(job_id), "approved": len(result.approvable)},
    )


def _fail(session_factory: SessionFactory, job_id: uuid.UUID, code: str, message: str) -> None:
    with session_factory() as session:
        job = session.get(IngestionJob, job_id)
        if job is None:
            return
        job.status = JobStatus.FAILED
        job.error_code = code
        job.error_message = message
        job.finished_at = utc_now()
    logger.info("ingestion job failed", extra={"job_id": str(job_id), "code": code})


def _company_named_in(extracted: ExtractedDocument, company: Company) -> bool:
    text = normalize_alias(" ".join(page.text for page in extracted.pages))
    names = {normalize_alias(company.name), *(alias.alias for alias in company.aliases)}
    return any(name in text for name in names)


def _store_results(session: Session, job_id: uuid.UUID, extracted: ExtractedDocument) -> None:
    job = session.scalar(select(IngestionJob).where(IngestionJob.id == job_id).with_for_update())
    if job is None or job.status is not JobStatus.RUNNING:
        raise ConflictError("job is no longer running", context={"job_id": str(job_id)})
    document = get_document(session, job.document_id)
    if document.company_id is None:
        raise ConflictError("document has no company", context={"document_id": str(document.id)})
    company = session.get_one(Company, document.company_id)

    for page in extracted.pages:
        session.add(
            DocumentPage(
                job_id=job.id,
                document_id=document.id,
                page_number=page.page_number,
                text=page.text,
                text_source=page.text_source,
                needs_ocr=page.needs_ocr,
                ocr_confidence=(
                    Decimal(str(round(page.ocr_confidence, 4)))
                    if page.ocr_confidence is not None
                    else None
                ),
                statement_type=page.tables[0].statement_type if len(page.tables) == 1 else None,
                statement_scope=page.tables[0].statement_scope if len(page.tables) == 1 else None,
                warnings=list(page.warnings),
            )
        )

    tables = [table for page in extracted.pages for table in page.tables]
    scope_fallback = document_scope_fallback(tables)
    unit_fallback = document_unit_fallback(tables, company.reporting_currency)
    normalized: list[NormalizedCandidate] = []
    for page in extracted.pages:
        method = (
            ExtractionMethod.OCR
            if page.text_source is TextSource.OCR
            else ExtractionMethod.PDF_TABLE
        )
        for table in page.tables:
            cells = [
                normalize_cell(
                    cell,
                    table,
                    method=method,
                    scope_fallback=scope_fallback,
                    unit_fallback=unit_fallback,
                    reporting_currency=company.reporting_currency,
                )
                for cell in table.cells
            ]
            identify_subtotals(table, cells)
            normalized.extend(cells)
    identity_confirmed = _company_named_in(extracted, company)
    reconciliations = validate_batch(
        normalized,
        DocumentContext(
            company_id=company.id,
            document_id=document.id,
            fiscal_year_end_month=company.fiscal_year_end_month,
            reporting_period_end=document.reporting_period_end,
            company_identity_confirmed=identity_confirmed,
        ),
    )

    superseded_identities = _supersede_earlier_candidates(session, job)
    rows = [_candidate_row(job, document, company, c) for c in normalized]
    _flag_already_approved(session, document.id, rows)
    session.add_all(rows)
    session.flush()
    refresh_conflicts(
        session,
        company.id,
        superseded_identities,
        actor=SYSTEM_ACTOR,
        reason=f"document '{document.title}' was re-extracted",
        new_job_id=job.id,
    )
    refresh_conflicts(
        session,
        company.id,
        [identity for row in rows if (identity := candidate_identity(row)) is not None],
        actor=SYSTEM_ACTOR,
        reason=f"document '{document.title}' was ingested",
        new_job_id=job.id,
    )

    warnings = list(extracted.warnings)
    if not identity_confirmed:
        warnings.append(
            f"the company name '{company.name}' was not found in the document; "
            "all candidates are blocked until a matching document is used"
        )
    if not rows:
        warnings.append("no statement values were found in the document")
    job.page_count = extracted.page_count
    job.candidate_count = len(rows)
    job.warnings = warnings
    job.reconciliations = [result.to_json() for result in reconciliations]
    job.status = JobStatus.SUCCEEDED_WITH_WARNINGS if warnings else JobStatus.SUCCEEDED
    job.finished_at = utc_now()
    session.flush()
    logger.info(
        "ingestion job finished",
        extra={"job_id": str(job.id), "candidates": len(rows), "status": job.status.value},
    )


def _supersede_earlier_candidates(session: Session, job: IngestionJob) -> list[Identity]:
    """Retire undecided candidates of the document's earlier jobs; returns their identities."""
    earlier = session.scalars(
        select(CandidateFact)
        .where(
            CandidateFact.document_id == job.document_id,
            CandidateFact.job_id != job.id,
            CandidateFact.status.in_(UNDECIDED),
        )
        .with_for_update()
    ).all()
    identities: list[Identity] = []
    for candidate in earlier:
        previous = candidate.status
        candidate.status = CandidateStatus.SUPERSEDED
        session.add(
            CandidateReviewEvent(
                candidate_id=candidate.id,
                action=ReviewAction.SUPERSEDED,
                from_status=previous,
                to_status=CandidateStatus.SUPERSEDED,
                actor=SYSTEM_ACTOR,
                note=f"document re-extracted by job {job.id}",
            )
        )
        if (identity := candidate_identity(candidate)) is not None:
            identities.append(identity)
    return identities


def _flag_already_approved(
    session: Session, document_id: uuid.UUID, rows: list[CandidateFact]
) -> None:
    """Block candidates that repeat a fact already approved from this document."""
    approved = {
        _fact_key(fact)
        for fact in session.scalars(
            select(FinancialFact).where(FinancialFact.source_document_id == document_id)
        )
    }
    if not approved:
        return
    for row in rows:
        identity = candidate_identity(row)
        if identity is not None and identity in approved:
            issues = [Issue.from_json(i) for i in row.issues]
            issues.append(
                error(
                    "already_approved",
                    "a fact for this item and period was already approved from this document",
                )
            )
            apply_status(row, issues)


def _fact_key(fact: FinancialFact) -> Identity:
    return (
        fact.concept,
        fact.statement_type,
        fact.statement_scope,
        fact.period_type,
        fact.period_start,
        fact.period_end,
    )


def _candidate_row(
    job: IngestionJob,
    document: SourceDocument,
    company: Company,
    candidate: NormalizedCandidate,
) -> CandidateFact:
    row = CandidateFact(
        id=uuid.uuid4(),
        job_id=job.id,
        document_id=document.id,
        company_id=company.id,
        page_number=candidate.page_number,
        table_reference=candidate.table_reference,
        line_text=candidate.line_text,
        column_header=candidate.column_header,
        note_reference=candidate.note_reference,
        original_label=candidate.original_label,
        original_value=candidate.original_value,
        extraction_method=candidate.extraction_method,
        extraction_confidence=candidate.extraction_confidence,
        concept=candidate.concept,
        mapping_method=candidate.mapping_method,
        original_scale=candidate.original_scale,
        normalized_value=candidate.normalized_value,
        currency=candidate.currency,
        unit=candidate.unit,
        period_start=candidate.period_start,
        period_end=candidate.period_end,
        period_type=candidate.period_type,
        statement_type=candidate.statement_type,
        statement_scope=candidate.statement_scope,
        transformation=[step.model_dump() for step in candidate.transformation],
    )
    apply_status(row, candidate.issues)
    return row


def fail_interrupted_jobs(session: Session) -> int:
    """Mark jobs left queued/running by a stopped process as failed.

    Call only at startup of the single process that runs jobs.
    """
    failed = session.scalars(
        update(IngestionJob)
        .where(IngestionJob.status.in_(ACTIVE_JOB_STATUSES))
        .values(
            status=JobStatus.FAILED,
            error_code="interrupted",
            error_message="The service stopped before this job finished; start a new job.",
            finished_at=utc_now(),
        )
        .returning(IngestionJob.id)
    ).all()
    return len(failed)
