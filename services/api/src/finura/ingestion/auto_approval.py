"""Automatic approval of candidates that another official document corroborates.

Policy ``corroboration-v5`` (owner decisions of 2026-10-30, 2026-11-15,
2026-11-29 and 2026-12-05; see docs/review.md). A pending candidate is approved
only when all of these hold:

1. it has no errors;
2. its only warnings are in ``ALLOWED_WARNINGS``, or are inferences the owner
   accepted for the company (``OWNER_ACCEPTED_WARNINGS``);
3. every reconciliation check its job ran on the same statement and scope passed;
4. something corroborates it: the same value for the same item and period in
   another document (a pending candidate or a verified fact), an exact
   cross-report flow equation (a period + the period that follows it = the two
   combined), or a full-precision third-party figure: exactly the same value,
   from a source known to report the candidate's scope, rounded no more coarsely
   than the printed figure (scstrade's PKR thousands for a statement in
   thousands; never a vendor that rounds to millions);
5. nothing disagrees: no other document or fact states a different value, no
   cross-report equation fails, and no third-party figure differs beyond both
   figures' precision.

A full-precision match shows the value was read correctly; it settles no
warning, so a candidate with a warning the owner has not accepted still needs
a person. Approvals go through
``review.approve_candidate``, so facts and audit rows are written exactly as for
a reviewer, under ``POLICY_ACTOR``. Changing a rule means a new
``POLICY_VERSION``, so audit rows always name the rules that approved a value.
"""

import uuid
from collections import defaultdict
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from finura.companies.models import Company
from finura.evidence.enums import EvidenceStatus
from finura.evidence.models import SourceDocument
from finura.financials.enums import FactUnit, StatementScope, StatementType
from finura.financials.models import FinancialFact
from finura.ingestion import review
from finura.ingestion.conflicts import UNDECIDED, Identity, candidate_identity, fact_identity
from finura.ingestion.models import CandidateFact, CandidateStatus, IngestionJob
from finura.observations import service as observations
from finura.observations.service import ExternalCheck
from finura.observations.types import CheckStatus as ExternalCheckStatus
from finura.validation.issues import Severity
from finura.validation.reconciliation import CHECK_STATEMENTS, CheckStatus

POLICY_VERSION = "corroboration-v5"
POLICY_ACTOR = f"policy:{POLICY_VERSION}"
ALLOWED_WARNINGS = frozenset({"ocr_value", "nil_value", "unit_inferred"})
"""Warnings the policy accepts for every company; any other warning needs a person.

``unit_inferred`` (v5): the scale borrowed from the document's other statements
is confirmed by the exact match rule 4 requires, since a wrong scale would be a
thousandfold off."""
OWNER_ACCEPTED_WARNINGS: dict[str, frozenset[str]] = {
    # Owner decision of 2026-11-15: an unlabelled statement in a document that also
    # presents labelled consolidated ones is the standalone statement, and EFERT's
    # "Amounts in thousand" are PKR.
    "EFERT": frozenset({"scope_inferred", "currency_inferred"}),
    # Owner decision of 2026-12-05: a report that labels no statement consolidated
    # presents the company's own statements (OGDC's and MARI's 2019 to 2024 quarterlies).
    "OGDC": frozenset({"scope_inferred", "scope_single_set"}),
    "MARI": frozenset({"scope_inferred", "scope_single_set"}),
    # Owner decision of 2026-11-29: the same standalone inference for FFC.
    "FFC": frozenset({"scope_inferred"}),
}
"""Inferences the owner accepted once for all of a company's documents."""


def accepted_warnings(symbol: str) -> frozenset[str]:
    return ALLOWED_WARNINGS | OWNER_ACCEPTED_WARNINGS.get(symbol, frozenset())


class FindingCode(StrEnum):
    # Corroborations.
    SAME_VALUE = "same_value"
    ARITHMETIC = "arithmetic"
    FULL_PRECISION_SOURCE = "full_precision_source"
    # Reasons a candidate is not approved automatically.
    ERRORS = "errors"
    MANUAL_WARNINGS = "manual_warnings"
    NOT_RECONCILED = "not_reconciled"
    NO_CORROBORATION = "no_corroboration"
    DOCUMENT_DISAGREES = "document_disagrees"
    FACT_DISAGREES = "fact_disagrees"
    ARITHMETIC_FAILS = "arithmetic_fails"
    VENDOR_DISAGREES = "vendor_disagrees"


@dataclass(frozen=True)
class Finding:
    code: FindingCode
    message: str


@dataclass(frozen=True)
class Reading:
    """A value a document states for one item and period."""

    identity: Identity
    value: Decimal
    document_id: uuid.UUID
    where: str
    """Where it is stated, e.g. "'FFC ... six months' page 5"."""
    is_fact: bool
    corroborates: bool
    """A pending candidate or a verified fact. Others only count against a value."""
    candidate_id: uuid.UUID | None = None


@dataclass(frozen=True)
class Evaluation:
    candidate: CandidateFact
    corroborations: tuple[Finding, ...]
    blockers: tuple[Finding, ...]

    @property
    def reasons(self) -> tuple[Finding, ...]:
        """Why the candidate is not approved automatically; empty when it is."""
        if self.corroborations:
            return self.blockers
        return (
            *self.blockers,
            Finding(
                FindingCode.NO_CORROBORATION,
                "no other official document or full-precision source confirms the value",
            ),
        )

    @property
    def eligible(self) -> bool:
        return not self.reasons


_Group = tuple[str, StatementType, StatementScope]
_Span = tuple[date, date]


class Evidence:
    """Every reading of a company's items, indexed for both kinds of corroboration."""

    def __init__(self, readings: Iterable[Reading]) -> None:
        self._by_identity: dict[Identity, list[Reading]] = defaultdict(list)
        self._spans: dict[_Group, dict[_Span, list[Reading]]] = defaultdict(
            lambda: defaultdict(list)
        )
        for reading in readings:
            self._by_identity[reading.identity].append(reading)
            concept, statement_type, scope, _, start, end = reading.identity
            if start is not None and reading.corroborates:
                self._spans[(concept, statement_type, scope)][(start, end)].append(reading)

    def readings(self, identity: Identity) -> list[Reading]:
        return self._by_identity.get(identity, [])

    def spans(self, group: _Group) -> dict[_Span, list[Reading]]:
        """Corroborating readings of one item's flows, by period (any period type)."""
        return self._spans.get(group, {})


# --- rules (no database access) -------------------------------------------------


def _warnings(candidate: CandidateFact) -> set[str]:
    return {i["code"] for i in candidate.issues if i["severity"] == Severity.WARNING}


def _issue_blockers(candidate: CandidateFact, accepted: frozenset[str]) -> list[Finding]:
    found: list[Finding] = []
    errors = sorted({i["code"] for i in candidate.issues if i["severity"] == Severity.ERROR})
    if errors or candidate.status is not CandidateStatus.PENDING_REVIEW:
        found.append(
            Finding(FindingCode.ERRORS, f"has errors: {', '.join(errors) or candidate.status}")
        )
    manual = sorted(_warnings(candidate) - accepted)
    if manual:
        found.append(
            Finding(
                FindingCode.MANUAL_WARNINGS,
                f"has warnings a person must check: {', '.join(manual)}",
            )
        )
    return found


def _reconciliation_blockers(
    candidate: CandidateFact, reconciliations: Sequence[dict[str, Any]]
) -> list[Finding]:
    """Failed checks of the candidate's job on its statement and scope.

    A check whose statement is unknown is taken to cover every statement.
    """
    if candidate.statement_type is None or candidate.statement_scope is None:
        return []
    return [
        Finding(
            FindingCode.NOT_RECONCILED,
            f"the statement does not reconcile: {check['description']} does not hold "
            f"for {check['period_end']}",
        )
        for check in reconciliations
        if check["scope"] == candidate.statement_scope
        and CHECK_STATEMENTS.get(check["check"], candidate.statement_type)
        is candidate.statement_type
        and check["status"] != CheckStatus.PASSED
    ]


def _same_value(reading: Reading, evidence: Evidence) -> tuple[list[Finding], list[Finding]]:
    corroborations: list[Finding] = []
    blockers: list[Finding] = []
    for other in evidence.readings(reading.identity):
        if other.candidate_id is not None and other.candidate_id == reading.candidate_id:
            continue
        if other.value != reading.value:
            code = FindingCode.FACT_DISAGREES if other.is_fact else FindingCode.DOCUMENT_DISAGREES
            blockers.append(Finding(code, f"{other.where} states {other.value:,}"))
        elif other.corroborates and other.document_id != reading.document_id:
            corroborations.append(
                Finding(FindingCode.SAME_VALUE, f"the same value in {other.where}")
            )
    return corroborations, blockers


@dataclass(frozen=True)
class _Term:
    span: _Span
    value: Decimal
    readings: tuple[Reading, ...]

    def describe(self, own: Reading) -> str:
        where = "this value" if self.readings == (own,) else self.readings[0].where
        return f"{self.span[0]} to {self.span[1]} {self.value:,} ({where})"


def _arithmetic(
    candidate: CandidateFact, reading: Reading, evidence: Evidence
) -> tuple[list[Finding], list[Finding]]:
    """Cross-report flow equations the candidate takes part in: A + B = C, where B
    starts the day after A ends and C covers both.

    Only monetary flows add up, and an equation counts only when another term
    comes from a different document (within one document it proves nothing the
    reconciliation checks do not).
    """
    concept, statement_type, scope, _, start, end = reading.identity
    if start is None or candidate.unit is not FactUnit.MONETARY:
        return [], []
    spans = evidence.spans((concept, statement_type, scope))
    own: _Span = (start, end)
    day = timedelta(days=1)
    equations: set[tuple[_Span, _Span, _Span]] = set()
    for first, last in spans:
        if first == start and last < end:  # the candidate is the combined period
            equations.add(((first, last), (last + day, end), own))
        if first == start and last > end:  # the candidate is the earlier period
            equations.add((own, (end + day, last), (first, last)))
        if last == end and first < start:  # the candidate is the later period
            equations.add(((first, start - day), own, (first, last)))

    def term(span: _Span) -> _Term | None:
        if span == own:
            return _Term(span, reading.value, (reading,))
        found = tuple(r for r in spans.get(span, []) if r.candidate_id != reading.candidate_id)
        values = {r.value for r in found}
        return _Term(span, values.pop(), found) if len(values) == 1 else None

    corroborations: list[Finding] = []
    blockers: list[Finding] = []
    for spans_of_equation in sorted(equations):
        terms = [term(span) for span in spans_of_equation]
        if any(t is None for t in terms):
            continue
        a, b, c = (t for t in terms if t is not None)
        others = [t for t in (a, b, c) if t.span != own]
        if all(r.document_id == reading.document_id for t in others for r in t.readings):
            continue
        text = f"{a.describe(reading)} + {b.describe(reading)} = {c.describe(reading)}"
        if a.value + b.value == c.value:
            corroborations.append(Finding(FindingCode.ARITHMETIC, text))
        else:
            blockers.append(
                Finding(
                    FindingCode.ARITHMETIC_FAILS,
                    f"{text} does not hold (difference {a.value + b.value - c.value:,})",
                )
            )
    return corroborations, blockers


def _vendor_blockers(checks: Sequence[ExternalCheck]) -> list[Finding]:
    return [
        Finding(
            FindingCode.VENDOR_DISAGREES,
            f"{check.source} reports {check.value:,} for {check.fiscal_label} "
            f"(rounded to {check.precision:,})",
        )
        for check in checks
        if check.status is ExternalCheckStatus.DIFFERS
    ]


def _vendor_corroborations(
    candidate: CandidateFact, checks: Sequence[ExternalCheck]
) -> list[Finding]:
    """Third-party figures that state exactly the candidate's value, in its scope,
    at least as precisely as the document prints it."""
    printed = observations.reported_precision(candidate.original_value, candidate.original_scale)
    return [
        Finding(
            FindingCode.FULL_PRECISION_SOURCE,
            f"{check.source} reports the same figure for {check.fiscal_label} "
            f"(to {check.precision:,})",
        )
        for check in checks
        if check.status is ExternalCheckStatus.AGREES
        and check.source_scope is not None
        and check.source_scope == candidate.statement_scope
        and check.difference == 0
        and check.precision <= printed
    ]


def assess(
    candidate: CandidateFact,
    *,
    where: str,
    evidence: Evidence,
    reconciliations: Sequence[dict[str, Any]],
    vendor_checks: Sequence[ExternalCheck],
    accepted: frozenset[str] = ALLOWED_WARNINGS,
) -> Evaluation:
    """Apply every rule to one candidate. ``evidence`` may include the candidate itself;
    ``accepted`` are the warnings the policy accepts for its company."""
    blockers = [
        *_issue_blockers(candidate, accepted),
        *_reconciliation_blockers(candidate, reconciliations),
        *_vendor_blockers(vendor_checks),
    ]
    corroborations = _vendor_corroborations(candidate, vendor_checks)
    identity = candidate_identity(candidate)
    if identity is not None and candidate.normalized_value is not None:
        reading = Reading(
            identity=identity,
            value=candidate.normalized_value,
            document_id=candidate.document_id,
            where=where,
            is_fact=False,
            corroborates=True,
            candidate_id=candidate.id,
        )
        for found, against in (
            _same_value(reading, evidence),
            _arithmetic(candidate, reading, evidence),
        ):
            corroborations += found
            blockers += against
    # Without duplicates: a source can report one figure under two names (EPS basic, diluted).
    return Evaluation(
        candidate,
        corroborations=tuple(dict.fromkeys(corroborations)),
        blockers=tuple(dict.fromkeys(blockers)),
    )


# --- evaluation and approval ------------------------------------------------------


def _where(title: str | None, page_number: int | None) -> str:
    page = f" page {page_number}" if page_number is not None else ""
    return f"'{title or 'another document'}'{page}"


def _readings(
    session: Session, company_id: uuid.UUID, concepts: set[str], titles: dict[uuid.UUID, str]
) -> Iterator[Reading]:
    """Undecided candidates and non-rejected facts of the company for these concepts."""
    for candidate in session.scalars(
        select(CandidateFact).where(
            CandidateFact.company_id == company_id,
            CandidateFact.status.in_(UNDECIDED),
            CandidateFact.concept.in_(concepts),
        )
    ):
        identity = candidate_identity(candidate)
        if identity is None or candidate.normalized_value is None:
            continue
        yield Reading(
            identity=identity,
            value=candidate.normalized_value,
            document_id=candidate.document_id,
            where=_where(titles.get(candidate.document_id), candidate.page_number),
            is_fact=False,
            corroborates=candidate.status is CandidateStatus.PENDING_REVIEW,
            candidate_id=candidate.id,
        )
    for fact in session.scalars(
        select(FinancialFact).where(
            FinancialFact.company_id == company_id,
            FinancialFact.validation_status != EvidenceStatus.REJECTED,
            FinancialFact.concept.in_(concepts),
        )
    ):
        verified = fact.validation_status is EvidenceStatus.VERIFIED
        yield Reading(
            identity=fact_identity(fact),
            value=fact.normalized_value,
            document_id=fact.source_document_id,
            where=f"the {'verified' if verified else 'unverified'} fact from "
            + _where(titles.get(fact.source_document_id), fact.page_number),
            is_fact=True,
            corroborates=verified,
        )


def evaluate(
    session: Session,
    company_id: uuid.UUID,
    candidates: Sequence[CandidateFact] | None = None,
    *,
    lock: bool = False,
) -> list[Evaluation]:
    """Evaluate the given candidates, or every pending one of the company. Read-only.

    ``lock`` locks the company's pending candidates, so none changes between
    evaluation and approval.
    """
    if candidates is None:
        statement = (
            select(CandidateFact)
            .where(
                CandidateFact.company_id == company_id,
                CandidateFact.status == CandidateStatus.PENDING_REVIEW,
            )
            .order_by(
                CandidateFact.document_id,
                CandidateFact.page_number,
                CandidateFact.created_at,
                CandidateFact.id,
            )
        )
        candidates = session.scalars(statement.with_for_update() if lock else statement).all()
    if not candidates:
        return []
    titles: dict[uuid.UUID, str] = dict(
        session.execute(
            select(SourceDocument.id, SourceDocument.title).where(
                SourceDocument.company_id == company_id
            )
        ).all()
    )
    concepts = {c.concept for c in candidates if c.concept is not None}
    evidence = Evidence(_readings(session, company_id, concepts, titles))
    reconciliations: dict[uuid.UUID, list[dict[str, Any]]] = dict(
        session.execute(
            select(IngestionJob.id, IngestionJob.reconciliations).where(
                IngestionJob.id.in_({c.job_id for c in candidates})
            )
        ).all()
    )
    vendor_checks = observations.external_checks(session, company_id, candidates)
    accepted = accepted_warnings(session.get_one(Company, company_id).symbol)
    return [
        assess(
            candidate,
            where=_where(titles.get(candidate.document_id), candidate.page_number),
            evidence=evidence,
            reconciliations=reconciliations.get(candidate.job_id, []),
            vendor_checks=vendor_checks.get(candidate.id, []),
            accepted=accepted,
        )
        for candidate in candidates
    ]


def approval_note(evaluation: Evaluation, *, triggered_by: str) -> str:
    note = (
        f"approved automatically by policy {POLICY_VERSION} (run by {triggered_by}); "
        "corroborated by " + "; ".join(f.message for f in evaluation.corroborations)
    )
    relied_on = sorted(_warnings(evaluation.candidate) - ALLOWED_WARNINGS)
    if relied_on:
        note += f"; warnings accepted by the owner for the company: {', '.join(relied_on)}"
    return note


@dataclass(frozen=True)
class AutoApprovalRun:
    evaluations: list[Evaluation]
    applied: bool

    @property
    def approvable(self) -> list[Evaluation]:
        return [e for e in self.evaluations if e.eligible]


def run(
    session: Session, company_id: uuid.UUID, *, triggered_by: str, apply: bool
) -> AutoApprovalRun:
    """Evaluate the company's pending candidates and, with ``apply``, approve every
    eligible one. All or nothing: one failed approval raises, and the caller's
    transaction rolls back every approval of the run."""
    evaluations = evaluate(session, company_id, lock=apply)
    if apply:
        for evaluation in evaluations:
            if evaluation.eligible:
                # Eligibility already limited the warnings to the accepted ones, and
                # the lock keeps them from changing since.
                review.approve_candidate(
                    session,
                    evaluation.candidate.id,
                    actor=POLICY_ACTOR,
                    note=approval_note(evaluation, triggered_by=triggered_by),
                    acknowledge_warnings=True,
                )
    return AutoApprovalRun(evaluations, applied=apply)
