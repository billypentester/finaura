"""Validation of a batch of candidate facts from one document.

Adds issues to the candidates; it never changes a value. Checks that need
other evidence (earlier documents, approved facts) take it as an argument so
this module stays free of database access.
"""

import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Protocol

from pydantic import ValidationError

from finura.financials.enums import (
    ExtractionMethod,
    FactUnit,
    PeriodType,
    StatementScope,
    StatementType,
)
from finura.financials.schemas import FinancialFactCreate
from finura.normalization.normalizer import NormalizedCandidate
from finura.validation.issues import Severity, error, has_errors, warning
from finura.validation.reconciliation import CheckStatus, ReconciliationResult, reconcile

Identity = tuple[object, ...]


@dataclass(frozen=True)
class DocumentContext:
    company_id: uuid.UUID
    document_id: uuid.UUID
    fiscal_year_end_month: int
    reporting_period_end: date | None
    company_identity_confirmed: bool


def validate_batch(
    candidates: list[NormalizedCandidate], context: DocumentContext
) -> list[ReconciliationResult]:
    """Validate one document's candidates in isolation.

    Conflicts between *different* values are evaluated afterwards against all
    stored evidence by ``ingestion.conflicts.refresh_conflicts``.
    """
    for candidate in candidates:
        _check_provenance(candidate)
        if not context.company_identity_confirmed:
            candidate.issues.append(
                error(
                    "company_identity_unconfirmed",
                    "the company's name was not found in the document text",
                )
            )
        _check_document_period(candidate, context)
        _check_fiscal_year(candidate, context)
    _check_duplicates(candidates)
    results = reconcile(candidates)
    for result in results:
        if result.status is CheckStatus.FAILED:
            issue = (error if result.severity is Severity.ERROR else warning)(
                "reconciliation_failed",
                f"{result.description} does not hold for {result.period_end.isoformat()} "
                f"(difference {result.difference:,}, tolerance {result.tolerance:,})",
            )
            for candidate in result.involved:
                candidate.issues.append(issue)
    for candidate in candidates:
        _check_fact_contract(candidate, context)
    return results


def _check_provenance(candidate: NormalizedCandidate) -> None:
    if candidate.page_number is None:
        candidate.issues.append(
            error("missing_page_reference", "the value is not tied to a page of the document")
        )


def _check_document_period(candidate: NormalizedCandidate, context: DocumentContext) -> None:
    end = context.reporting_period_end
    if end is not None and candidate.period_end is not None and candidate.period_end > end:
        candidate.issues.append(
            error(
                "period_after_document_period",
                f"period ends {candidate.period_end.isoformat()}, after the document's "
                f"reporting period end {end.isoformat()}",
            )
        )


def _check_fiscal_year(candidate: NormalizedCandidate, context: DocumentContext) -> None:
    if candidate.period_type not in (PeriodType.YEAR_TO_DATE, PeriodType.ANNUAL):
        return
    start = candidate.period_start
    expected_month = context.fiscal_year_end_month % 12 + 1
    if start is not None and (start.month, start.day) != (expected_month, 1):
        candidate.issues.append(
            warning(
                "fiscal_year_mismatch",
                f"a cumulative period starting {start.isoformat()} does not start at the "
                f"company's fiscal year start (month {expected_month})",
            )
        )


def _check_duplicates(candidates: list[NormalizedCandidate]) -> None:
    """The same value read twice for the same item and period in one document."""
    by_identity: dict[Identity, list[NormalizedCandidate]] = defaultdict(list)
    for candidate in candidates:
        identity = candidate.identity()
        if identity is not None and candidate.normalized_value is not None:
            by_identity[identity].append(candidate)
    for group in by_identity.values():
        first = group[0]
        for duplicate in group[1:]:
            if duplicate.normalized_value == first.normalized_value:
                duplicate.issues.append(
                    error(
                        "duplicate_in_document",
                        f"the same value was already read on page {first.page_number}",
                    )
                )


def _check_fact_contract(candidate: NormalizedCandidate, context: DocumentContext) -> None:
    """Run the financial-fact contract on candidates that are otherwise complete."""
    if has_errors(candidate.issues) or candidate.identity() is None:
        return
    try:
        to_fact_create(candidate, context.company_id, context.document_id)
    except ValidationError as exc:
        messages = "; ".join(e["msg"] for e in exc.errors())
        candidate.issues.append(error("fact_contract_violation", messages))


class CandidateFields(Protocol):
    """Fields shared by in-memory candidates and stored ``CandidateFact`` rows."""

    @property
    def concept(self) -> str | None: ...
    @property
    def original_label(self) -> str: ...
    @property
    def original_value(self) -> str: ...
    @property
    def original_scale(self) -> Decimal | None: ...
    @property
    def normalized_value(self) -> Decimal | None: ...
    @property
    def currency(self) -> str | None: ...
    @property
    def unit(self) -> FactUnit | None: ...
    @property
    def period_start(self) -> date | None: ...
    @property
    def period_end(self) -> date | None: ...
    @property
    def period_type(self) -> PeriodType | None: ...
    @property
    def statement_type(self) -> StatementType | None: ...
    @property
    def statement_scope(self) -> StatementScope | None: ...
    @property
    def page_number(self) -> int | None: ...
    @property
    def table_reference(self) -> str | None: ...
    @property
    def extraction_method(self) -> ExtractionMethod: ...
    @property
    def extraction_confidence(self) -> Decimal | None: ...
    @property
    def transformation(self) -> Sequence[object]: ...


def to_fact_create(
    candidate: CandidateFields, company_id: uuid.UUID, document_id: uuid.UUID
) -> FinancialFactCreate:
    """Build the financial-fact contract; raises ``ValidationError`` if it is not met."""
    return FinancialFactCreate.model_validate(
        {
            "company_id": company_id,
            "concept": candidate.concept,
            "original_label": candidate.original_label,
            "original_value": candidate.original_value,
            "original_scale": candidate.original_scale,
            "normalized_value": candidate.normalized_value,
            "currency": candidate.currency,
            "unit": candidate.unit,
            "period_start": candidate.period_start,
            "period_end": candidate.period_end,
            "period_type": candidate.period_type,
            "statement_type": candidate.statement_type,
            "statement_scope": candidate.statement_scope,
            "source_document_id": document_id,
            "page_number": candidate.page_number,
            "table_reference": candidate.table_reference,
            "extraction_method": candidate.extraction_method,
            "extraction_confidence": candidate.extraction_confidence,
            "transformation": list(candidate.transformation),
        }
    )
