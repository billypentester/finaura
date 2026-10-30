"""Shared integration fixtures: the ingestion pipeline on SYNTHETIC documents."""

import uuid
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from finura.core.config import Settings
from finura.evidence.models import DocumentType, SourceDocument
from finura.financials.enums import PeriodType
from finura.ingestion import service
from finura.ingestion.models import CandidateFact, IngestionJob
from finura.ingestion.storage import DocumentStore
from tests.factories import synthetic_company
from tests.fixtures.pdf_builder import Document, build_pdf

ACTOR = "test:reviewer"


@dataclass
class Pipeline:
    session: Session
    settings: Settings
    store: DocumentStore
    sessions: Callable[[], AbstractContextManager[Session]]
    tmp: Path

    def pdf(self, document: Document, name: str | None = None) -> Path:
        return build_pdf(document, self.tmp / (name or f"{uuid.uuid4()}.pdf"))

    def register(
        self,
        path: Path,
        *,
        company: str = "SYNTH",
        source: str = "manual_upload",
        usage_restrictions: str | None = None,
    ) -> SourceDocument:
        staged = self.store.copy_in(path, max_bytes=self.settings.max_upload_bytes)
        registration = service.DocumentRegistration(
            company_symbol=company,
            document_type=DocumentType.QUARTERLY_REPORT,
            title=f"SYNTHETIC {path.stem}",
            original_filename=path.name,
            source_code=source,
            usage_restrictions=usage_restrictions,
        )
        return service.register_document(
            self.session, self.store, staged, registration, actor=ACTOR, settings=self.settings
        )

    def ingest(self, document: Document, *, company: str = "SYNTH") -> IngestionJob:
        registered = self.register(self.pdf(document), company=company)
        job = service.create_job(self.session, registered.id, actor=ACTOR, settings=self.settings)
        service.run_job(self.sessions, job.id, settings=self.settings)
        self.session.refresh(job)
        return job

    def candidates(self, job: IngestionJob, **filters: object) -> list[CandidateFact]:
        statement = select(CandidateFact).where(CandidateFact.job_id == job.id)
        for name, value in filters.items():
            statement = statement.where(getattr(CandidateFact, name) == value)
        return list(self.session.scalars(statement.order_by(CandidateFact.created_at)).all())

    def candidate(
        self, job: IngestionJob, concept: str, period_type: PeriodType, **kw: object
    ) -> CandidateFact:
        found = [
            c
            for c in self.candidates(job, concept=concept, period_type=period_type, **kw)
            if c.period_end is not None and c.period_end.year == 2025
        ]
        assert len(found) == 1, found
        return found[0]


@pytest.fixture
def pipeline(
    seeded_session: Session,
    test_settings: Settings,
    job_sessions: Callable[[], AbstractContextManager[Session]],
    tmp_path: Path,
) -> Pipeline:
    synthetic_company(seeded_session)
    return Pipeline(
        session=seeded_session,
        settings=test_settings,
        store=service.document_store(test_settings),
        sessions=job_sessions,
        tmp=tmp_path,
    )
