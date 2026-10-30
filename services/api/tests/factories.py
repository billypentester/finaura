"""Builders for valid test records. Values are synthetic, not real FFC figures."""

import hashlib
import uuid
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from finura.companies.models import Company, IdentityVerificationStatus, ListingStatus
from finura.db.base import utc_now
from finura.evidence.enums import EvidenceStatus
from finura.evidence.models import DocumentOrigin, DocumentType, SourceDocument
from finura.financials.enums import (
    ExtractionMethod,
    FactUnit,
    PeriodType,
    StatementScope,
    StatementType,
)
from finura.financials.schemas import FinancialFactCreate
from finura.sources.models import Source


def fact_payload(**overrides: Any) -> FinancialFactCreate:
    """A valid quarterly revenue fact; override any field to build an invalid one."""
    values: dict[str, Any] = {
        "company_id": uuid.uuid4(),
        "concept": "revenue",
        "original_label": "Turnover - net",
        "original_value": "1,234,567",
        "original_scale": Decimal(1000),
        "normalized_value": Decimal(1_234_567_000),
        "currency": "PKR",
        "unit": FactUnit.MONETARY,
        "period_start": date(2025, 1, 1),
        "period_end": date(2025, 3, 31),
        "period_type": PeriodType.QUARTER,
        "statement_type": StatementType.PROFIT_OR_LOSS,
        "statement_scope": StatementScope.UNCONSOLIDATED,
        "source_document_id": uuid.uuid4(),
        "page_number": 4,
        "table_reference": "Statement of profit or loss",
        "extraction_method": ExtractionMethod.FIXTURE,
    }
    values.update(overrides)
    return FinancialFactCreate(**values)


def company(session: Session, symbol: str = "FFC") -> Company:
    found = session.scalar(select(Company).where(Company.symbol == symbol))
    if found is None:
        raise LookupError(f"seed data has no company {symbol}")
    return found


def fixture_document(
    session: Session, company_id: uuid.UUID, *, content: bytes = b"doc"
) -> SourceDocument:
    source = session.scalar(select(Source).where(Source.code == "test_fixture"))
    assert source is not None
    document = SourceDocument(
        source_id=source.id,
        company_id=company_id,
        document_type=DocumentType.QUARTERLY_REPORT,
        origin=DocumentOrigin.FIXTURE,
        title="Synthetic quarterly report",
        content_sha256=hashlib.sha256(content).hexdigest(),
        storage_key=f"fixtures/{uuid.uuid4()}.pdf",
        media_type="application/pdf",
        byte_size=len(content),
        retrieved_at=utc_now(),
        evidence_status=EvidenceStatus.PROVISIONAL,
    )
    session.add(document)
    session.flush()
    return document


def synthetic_company(session: Session) -> Company:
    """A fictional company matching the name printed on the synthetic PDFs."""
    from tests.fixtures.pdf_builder import SYNTHETIC_COMPANY_NAME  # noqa: PLC0415

    existing = session.scalar(select(Company).where(Company.symbol == "SYNTH"))
    if existing is not None:
        return existing
    record = Company(
        symbol="SYNTH",
        name=SYNTHETIC_COMPANY_NAME,
        sector_code="FERTILIZER",
        listing_status=ListingStatus.LISTED,
        fiscal_year_end_month=12,
        reporting_currency="PKR",
        identity_status=IdentityVerificationStatus.PROVISIONAL,
    )
    session.add(record)
    session.flush()
    return record
