import uuid
from datetime import date
from decimal import Decimal
from typing import Annotated, Any

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints

from finura.evidence.enums import EvidenceStatus
from finura.evidence.models import DocumentOrigin, DocumentType
from finura.extraction.types import TextSource
from finura.financials.enums import (
    ExtractionMethod,
    FactUnit,
    PeriodType,
    StatementScope,
    StatementType,
)
from finura.financials.schemas import TransformationStep
from finura.ingestion.auto_approval import POLICY_VERSION, Evaluation, FindingCode
from finura.ingestion.models import (
    BatchDecision,
    BatchStatus,
    CandidateStatus,
    JobStatus,
    ReviewAction,
)
from finura.observations.schemas import ExternalCheckRead
from finura.validation.issues import Severity

ReviewText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class CandidateCounts(BaseModel):
    pending_review: int
    blocked: int
    approved: int
    rejected: int
    superseded: int


class ExtractionSummary(BaseModel):
    """A document's latest extraction job: how far processing and review have got."""

    job_id: uuid.UUID
    status: JobStatus
    created_at: AwareDatetime
    finished_at: AwareDatetime | None
    candidate_count: int
    candidates: CandidateCounts


class DocumentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    company_id: uuid.UUID | None
    document_type: DocumentType
    origin: DocumentOrigin
    title: str
    source_url: str | None
    original_filename: str | None
    content_sha256: str
    byte_size: int
    page_count: int | None
    publication_date: date | None
    reporting_period_end: date | None
    usage_restrictions: str | None
    registered_by: str | None
    retrieved_at: AwareDatetime
    evidence_status: EvidenceStatus
    latest_extraction: ExtractionSummary | None = None
    """None until the document has been extracted."""


class DocumentList(BaseModel):
    items: list[DocumentRead]
    total: int
    limit: int
    offset: int


class PageRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    job_id: uuid.UUID
    page_number: int
    text: str
    text_source: TextSource
    needs_ocr: bool
    ocr_confidence: Decimal | None
    statement_type: StatementType | None
    statement_scope: StatementScope | None
    warnings: list[str]


class ReconciliationRead(BaseModel):
    check: str
    description: str
    scope: StatementScope
    period_end: date
    status: str
    left: Decimal
    right: Decimal
    difference: Decimal
    tolerance: Decimal


class JobRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    document_id: uuid.UUID
    status: JobStatus
    requested_by: str
    extractor_version: str
    ocr_enabled: bool
    page_count: int | None
    candidate_count: int
    candidates: CandidateCounts
    warnings: list[str]
    reconciliations: list[ReconciliationRead]
    error_code: str | None
    error_message: str | None
    created_at: AwareDatetime
    started_at: AwareDatetime | None
    finished_at: AwareDatetime | None


class IssueRead(BaseModel):
    code: str
    severity: Severity
    message: str


class ReviewEventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    action: ReviewAction
    from_status: CandidateStatus
    to_status: CandidateStatus
    actor: str
    note: str
    batch_id: uuid.UUID | None
    evidence: dict[str, Any] | None
    created_at: AwareDatetime


class AutoApprovalFindingRead(BaseModel):
    code: FindingCode
    message: str


class AutoApprovalRead(BaseModel):
    """How the corroboration policy assesses a pending candidate."""

    policy: str
    eligible: bool
    """Approvable now; the policy approves it on its next run."""
    corroborations: list[AutoApprovalFindingRead]
    reasons: list[AutoApprovalFindingRead]
    """Why it is not approved automatically (empty when eligible)."""

    @classmethod
    def from_evaluation(cls, evaluation: Evaluation) -> "AutoApprovalRead":
        return cls(
            policy=POLICY_VERSION,
            eligible=evaluation.eligible,
            corroborations=[
                AutoApprovalFindingRead(code=f.code, message=f.message)
                for f in evaluation.corroborations
            ],
            reasons=[
                AutoApprovalFindingRead(code=f.code, message=f.message) for f in evaluation.reasons
            ],
        )


class CandidateRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    job_id: uuid.UUID
    document_id: uuid.UUID
    company_id: uuid.UUID
    status: CandidateStatus
    page_number: int | None
    table_reference: str | None
    line_text: str
    column_header: str
    note_reference: str | None
    original_label: str
    original_value: str
    extraction_method: ExtractionMethod
    extraction_confidence: Decimal | None
    concept: str | None
    mapping_method: str | None
    original_scale: Decimal | None
    normalized_value: Decimal | None
    currency: str | None
    unit: FactUnit | None
    period_start: date | None
    period_end: date | None
    period_type: PeriodType | None
    statement_type: StatementType | None
    statement_scope: StatementScope | None
    transformation: list[TransformationStep]
    issues: list[IssueRead]
    approved_fact_id: uuid.UUID | None
    reviewed_by: str | None
    reviewed_at: AwareDatetime | None
    review_note: str | None
    review_events: list[ReviewEventRead]
    external_checks: list[ExternalCheckRead] = []
    """Third-party figures for the same item and period (filled by list endpoints)."""
    auto_approval: AutoApprovalRead | None = None
    """The corroboration policy's assessment of a pending candidate (filled by list endpoints)."""


class CandidateList(BaseModel):
    items: list[CandidateRead]
    total: int
    limit: int
    offset: int


class ApproveRequest(BaseModel):
    note: ReviewText
    acknowledge_warnings: bool = False


class RejectRequest(BaseModel):
    reason: ReviewText


IssueCode = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,63}$")]


class BatchFilters(BaseModel):
    """Narrow a batch. Eligibility rules always apply on top of these."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    document_id: uuid.UUID | None = None
    statement_type: StatementType | None = None
    statement_scope: StatementScope | None = None
    period_type: PeriodType | None = None
    period_end: date | None = None
    concept: Annotated[str, StringConstraints(max_length=128)] | None = None


class BatchCreate(BaseModel):
    company_symbol: Annotated[str, StringConstraints(min_length=1, max_length=16)]
    decision: BatchDecision
    filters: BatchFilters = BatchFilters()
    acknowledge_warnings: list[IssueCode] = []
    """Warning codes the reviewer accepts for this approval batch. None by default."""


class BatchItemRead(BaseModel):
    position: int
    candidate_id: uuid.UUID
    status: CandidateStatus
    document_id: uuid.UUID
    page_number: int | None
    original_label: str
    original_value: str
    concept: str | None
    normalized_value: Decimal | None
    currency: str | None
    statement_type: StatementType | None
    statement_scope: StatementScope | None
    period_type: PeriodType | None
    period_start: date | None
    period_end: date | None
    issue_codes: list[str]


class BatchRead(BaseModel):
    id: uuid.UUID
    company_id: uuid.UUID
    decision: BatchDecision
    status: BatchStatus
    filters: dict[str, str]
    acknowledged_warnings: list[str]
    item_count: int
    fingerprint: str
    created_by: str
    created_at: AwareDatetime
    expires_at: AwareDatetime
    applied_by: str | None
    applied_at: AwareDatetime | None
    note: str | None
    items: list[BatchItemRead]


class BatchApply(BaseModel):
    note: ReviewText
    confirm_item_count: Annotated[int, Field(ge=1)]
    """Must equal the previewed item count: the explicit confirmation step."""


class BatchAuditEntry(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    candidate_id: uuid.UUID
    action: ReviewAction
    from_status: CandidateStatus
    to_status: CandidateStatus
    actor: str
    note: str
    created_at: AwareDatetime
    evidence: dict[str, Any] | None
