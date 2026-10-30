"""The database enforces the fact contract even when the Pydantic layer is bypassed."""

import uuid
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from finura.companies.models import Company, IdentityVerificationStatus, ListingStatus
from finura.db.all_models import Base
from finura.db.base import utc_now
from finura.db.seed import seed_reference_data
from finura.evidence.enums import EvidenceStatus
from finura.evidence.models import DocumentOrigin, DocumentType, SourceDocument
from finura.financials.models import FinancialFact
from tests.factories import company, fact_payload, fixture_document

pytestmark = pytest.mark.integration


def test_migrations_match_orm_models(engine: Engine) -> None:
    with engine.connect() as connection:
        diff = compare_metadata(MigrationContext.configure(connection), Base.metadata)
    assert diff == []


def _raw_fact(session: Session, **overrides: Any) -> FinancialFact:
    ffc = company(session)
    document = fixture_document(session, ffc.id)
    values = fact_payload(company_id=ffc.id, source_document_id=document.id).model_dump(
        exclude={"transformation"}
    )
    values.update(validation_status=EvidenceStatus.PROVISIONAL, transformation=[])
    values.update(overrides)
    return FinancialFact(**values)


def _assert_rejected(session: Session, record: object, constraint: str) -> None:
    session.add(record)
    with pytest.raises(IntegrityError, match=constraint), session.begin_nested():
        session.flush()


def test_instant_fact_with_period_start_is_rejected(seeded_session: Session) -> None:
    fact = _raw_fact(seeded_session, period_type="instant")
    _assert_rejected(seeded_session, fact, "instant_has_no_start")


def test_monetary_fact_without_currency_is_rejected(seeded_session: Session) -> None:
    fact = _raw_fact(seeded_session, currency=None)
    _assert_rejected(seeded_session, fact, "currency_matches_unit")


def test_non_positive_scale_is_rejected(seeded_session: Session) -> None:
    fact = _raw_fact(seeded_session, original_scale=Decimal(0))
    _assert_rejected(seeded_session, fact, "original_scale_positive")


def test_unknown_enum_value_is_rejected(seeded_session: Session) -> None:
    # Bypasses the Python enum to prove the CHECK constraint exists in the database.
    fact = _raw_fact(seeded_session)
    seeded_session.add(fact)
    seeded_session.flush()
    with pytest.raises(IntegrityError, match="statement_scope"), seeded_session.begin_nested():
        seeded_session.connection().exec_driver_sql(
            "UPDATE financial_facts SET statement_scope = 'combined' WHERE id = %s",
            (fact.id,),
        )


def test_duplicate_instant_fact_is_rejected_despite_null_period_start(
    seeded_session: Session,
) -> None:
    first = _raw_fact(
        seeded_session, concept="total_assets", period_type="instant", period_start=None
    )
    seeded_session.add(first)
    seeded_session.flush()
    duplicate = FinancialFact(
        **{
            column.key: getattr(first, column.key)
            for column in FinancialFact.__table__.columns
            if column.key not in {"id", "created_at", "updated_at"}
        }
    )
    _assert_rejected(seeded_session, duplicate, "uq_financial_facts_identity")


def test_same_fact_from_two_documents_is_allowed(seeded_session: Session) -> None:
    # Comparative columns repeat prior-period figures; both copies are kept and
    # reconciled by validation rather than silently deduplicated.
    ffc = company(seeded_session)
    for content in (b"q1-report", b"q2-report-with-comparatives"):
        document = fixture_document(seeded_session, ffc.id, content=content)
        values = fact_payload(company_id=ffc.id, source_document_id=document.id).model_dump(
            exclude={"transformation"}
        )
        seeded_session.add(
            FinancialFact(**values, validation_status=EvidenceStatus.PROVISIONAL, transformation=[])
        )
    seeded_session.flush()


def test_duplicate_document_content_is_rejected(seeded_session: Session) -> None:
    ffc = company(seeded_session)
    fixture_document(seeded_session, ffc.id, content=b"same-bytes")
    with pytest.raises(IntegrityError, match="content_sha256"), seeded_session.begin_nested():
        fixture_document(seeded_session, ffc.id, content=b"same-bytes")


def test_retrieved_document_requires_source_url(seeded_session: Session) -> None:
    document = fixture_document(seeded_session, company(seeded_session).id)
    document.origin = DocumentOrigin.RETRIEVED
    with (
        pytest.raises(IntegrityError, match="retrieved_has_source_url"),
        seeded_session.begin_nested(),
    ):
        seeded_session.flush()


def test_uploaded_document_requires_filename(seeded_session: Session) -> None:
    ffc = company(seeded_session)
    source_document = fixture_document(seeded_session, ffc.id)
    upload = SourceDocument(
        source_id=source_document.source_id,
        company_id=ffc.id,
        document_type=DocumentType.ANNUAL_REPORT,
        origin=DocumentOrigin.UPLOADED,
        title="Upload",
        content_sha256="a" * 64,
        storage_key="uploads/x.pdf",
        media_type="application/pdf",
        byte_size=10,
        retrieved_at=utc_now(),
        evidence_status=EvidenceStatus.PROVISIONAL,
    )
    _assert_rejected(seeded_session, upload, "uploaded_has_filename")


def test_verified_company_requires_identity_provenance(db_session: Session) -> None:
    seed_reference_data(db_session)
    record = Company(
        id=uuid.uuid4(),
        symbol="TEST",
        name="Test Company Limited",
        sector_code="FERTILIZER",
        listing_status=ListingStatus.LISTED,
        fiscal_year_end_month=12,
        reporting_currency="PKR",
        identity_status=IdentityVerificationStatus.VERIFIED,
    )
    _assert_rejected(db_session, record, "verified_identity_has_provenance")


def test_lowercase_symbol_is_rejected(db_session: Session) -> None:
    seed_reference_data(db_session)
    record = Company(
        symbol="ffc2",
        name="Lowercase",
        sector_code="FERTILIZER",
        listing_status=ListingStatus.LISTED,
        fiscal_year_end_month=12,
        reporting_currency="PKR",
        identity_status=IdentityVerificationStatus.PROVISIONAL,
    )
    _assert_rejected(db_session, record, "symbol_uppercase")


def test_period_order_is_enforced(seeded_session: Session) -> None:
    fact = _raw_fact(seeded_session, period_start=date(2025, 4, 1), period_end=date(2025, 3, 31))
    _assert_rejected(seeded_session, fact, "period_order")
