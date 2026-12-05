"""Turning an extracted cell into a candidate fact.

Each field is filled only from evidence in the document. When a field cannot
be determined, it stays ``None`` and an issue explains why; the candidate is
still kept so the reviewer can see what was read.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from finura.extraction.types import ExtractedCell, StatementTable
from finura.financials.enums import (
    MONETARY_UNITS,
    ExtractionMethod,
    FactUnit,
    PeriodType,
    StatementScope,
    StatementType,
)
from finura.financials.schemas import TransformationStep
from finura.normalization.numbers import NumberFormatError, parse_reported_number
from finura.normalization.periods import AmbiguousPeriodError, parse_column_period
from finura.normalization.taxonomy import PeriodNature, lookup, requires_negative
from finura.normalization.units import Unit, parse_unit_declaration, row_currency_marker
from finura.validation.issues import Issue, error, warning

MAPPING_METHOD = "taxonomy_exact"


@dataclass
class NormalizedCandidate:
    """Candidate fields before persistence. ``None`` means "not determined"."""

    page_number: int | None
    table_reference: str | None
    line_text: str
    column_header: str
    note_reference: str | None
    original_label: str
    original_value: str
    extraction_method: ExtractionMethod
    extraction_confidence: Decimal | None
    concept: str | None = None
    mapping_method: str | None = None
    original_scale: Decimal | None = None
    normalized_value: Decimal | None = None
    currency: str | None = None
    unit: FactUnit | None = None
    period_start: date | None = None
    period_end: date | None = None
    period_type: PeriodType | None = None
    statement_type: StatementType | None = None
    statement_scope: StatementScope | None = None
    transformation: list[TransformationStep] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)

    def identity(self) -> tuple[object, ...] | None:
        """What the value is *of*; ``None`` until every part is known."""
        parts = (
            self.concept,
            self.statement_type,
            self.statement_scope,
            self.period_type,
            self.period_start,
            self.period_end,
        )
        # period_start is legitimately None for instants.
        required = parts[:4] + parts[5:]
        return parts if all(p is not None for p in required) else None


@dataclass(frozen=True)
class ScopeFallback:
    """The scope to assume for a heading that states none, and the document's evidence."""

    scope: StatementScope
    code: str
    """The warning recorded on each candidate it is applied to."""
    evidence: str


@dataclass(frozen=True)
class UnitFallback:
    """The unit line to assume for a statement whose own could not be read."""

    unit_text: str
    pages: tuple[int, ...]
    """Where the document's other statements declare it."""


def normalize_cell(
    cell: ExtractedCell,
    table: StatementTable,
    *,
    method: ExtractionMethod,
    scope_fallback: ScopeFallback | None = None,
    unit_fallback: UnitFallback | None = None,
    reporting_currency: str | None = None,
) -> NormalizedCandidate:
    """Normalize one cell.

    ``scope_fallback`` is the scope to assume for a heading that states none,
    when the document itself supplies the evidence (see ``document_scope_fallback``).
    ``unit_fallback`` is the unit line to assume for a statement whose own unit
    line could not be read (see ``document_unit_fallback``).
    ``reporting_currency`` (the company's) is assumed for a unit line that states
    only a scale ("Amounts in thousand"). Each assumption is recorded as a
    warning the reviewer must acknowledge.
    """
    candidate = NormalizedCandidate(
        page_number=cell.page_number,
        table_reference=cell.table_reference,
        line_text=cell.line_text,
        column_header=cell.column_header,
        note_reference=cell.note_reference,
        original_label=cell.label,
        original_value=cell.value_text,
        extraction_method=method,
        extraction_confidence=(
            Decimal(str(round(cell.confidence, 4))) if cell.confidence is not None else None
        ),
        statement_type=table.statement_type,
        statement_scope=table.statement_scope,
    )
    issues = candidate.issues

    if method is ExtractionMethod.OCR:
        issues.append(
            warning(
                "ocr_value",
                f"read by OCR with confidence {cell.confidence or 0:.2f}; "
                "compare with the page image before approving",
            )
        )
    if table.statement_scope is None and table.scope_evidence is None and scope_fallback:
        candidate.statement_scope = scope_fallback.scope
        issues.append(
            warning(
                scope_fallback.code,
                f"the heading states no scope; read as {scope_fallback.scope.value} because "
                f"{scope_fallback.evidence}",
            )
        )
        candidate.transformation.append(
            TransformationStep(
                operation="infer_scope",
                description=f"scope {scope_fallback.scope.value}: heading '{table.title}' has "
                f"none, and {scope_fallback.evidence}",
            )
        )
    elif table.statement_scope is None:
        detail = f" ({table.scope_evidence})" if table.scope_evidence else ""
        issues.append(
            error(
                "ambiguous_scope",
                f"the statement heading does not state consolidated or unconsolidated{detail}",
            )
        )

    concept = lookup(table.statement_type, cell.label) if cell.label else None
    if concept is None:
        issues.append(
            error(
                "unmapped_label",
                f"label '{cell.label}' is not a recognised "
                f"{table.statement_type.value.replace('_', ' ')} line item"
                if cell.label
                else "the value has no row label",
            )
        )
    else:
        candidate.concept = concept.key
        candidate.mapping_method = MAPPING_METHOD
        candidate.unit = concept.unit

    _normalize_value(
        candidate,
        cell,
        table,
        concept.unit if concept else None,
        unit_fallback=unit_fallback,
        reporting_currency=reporting_currency,
    )
    if (
        concept is not None
        and candidate.normalized_value is not None
        and candidate.normalized_value > 0
        and requires_negative(table.statement_type, cell.label, concept)
    ):
        issues.append(
            error(
                "sign_ambiguous",
                f"'{cell.label}' describes an outflow or decrease but '{cell.value_text}' is "
                "printed without parentheses; the sign cannot be determined",
            )
        )
    if (
        concept is not None
        and concept.inflow
        and candidate.normalized_value is not None
        and candidate.normalized_value < 0
    ):
        issues.append(
            error(
                "sign_ambiguous",
                f"'{cell.label}' is never negative but '{cell.value_text}' is printed in "
                "parentheses; the value probably belongs to another line",
            )
        )
    _normalize_period(candidate, cell, table, concept.nature if concept else None)
    return candidate


def _normalize_value(
    candidate: NormalizedCandidate,
    cell: ExtractedCell,
    table: StatementTable,
    unit: FactUnit | None,
    *,
    unit_fallback: UnitFallback | None,
    reporting_currency: str | None,
) -> None:
    try:
        parsed = parse_reported_number(cell.value_text)
    except NumberFormatError as exc:
        candidate.issues.append(error("invalid_number", str(exc)))
        return
    candidate.transformation.extend(parsed.steps)
    if parsed.is_dash:
        candidate.issues.append(
            warning("nil_value", f"'{cell.value_text}' was read as 0 (nil); confirm on the page")
        )

    unit_text = table.unit_text
    if unit_text is None and unit_fallback is not None and unit is not FactUnit.MONETARY_PER_SHARE:
        unit_text = unit_fallback.unit_text
        candidate.issues.append(
            warning(
                "unit_inferred",
                f"no unit line could be read for this statement; read as '{unit_text}', the "
                f"unit every other statement in the document declares (pages "
                f"{', '.join(str(p) for p in unit_fallback.pages)}). Check the unit on the page",
            )
        )
        candidate.transformation.append(
            TransformationStep(
                operation="infer_unit",
                description=f"unit '{unit_text}' from the document's other statements",
            )
        )
    declared = _declared_unit(cell, unit_text, unit, reporting_currency)
    if declared is None:
        if unit in MONETARY_UNITS or unit is None:
            candidate.issues.append(
                error(
                    "missing_unit",
                    "no currency/unit declaration applies to this value"
                    + (
                        " (per-share values need a unit on their own row)"
                        if unit is FactUnit.MONETARY_PER_SHARE
                        else ""
                    ),
                )
            )
        return

    if not declared.currency_stated:
        candidate.issues.append(
            warning(
                "currency_inferred",
                f"'{unit_text}' states no currency; read as {declared.currency}, the "
                "company's reporting currency. Check the statement's currency on the page",
            )
        )
    candidate.currency = declared.currency
    candidate.original_scale = declared.scale
    candidate.normalized_value = parsed.value * declared.scale
    if declared.scale != 1:
        candidate.transformation.append(
            TransformationStep(
                operation="apply_scale",
                description=f"multiplied by {declared.scale:,} for '{unit_text}'",
            )
        )


def _declared_unit(
    cell: ExtractedCell,
    unit_text: str | None,
    unit: FactUnit | None,
    reporting_currency: str | None,
) -> Unit | None:
    if unit is FactUnit.MONETARY_PER_SHARE:
        # Per-share rows are not in the table's thousands; they must say so themselves.
        return row_currency_marker(cell.label)
    return parse_unit_declaration(unit_text, assumed_currency=reporting_currency)


def _normalize_period(
    candidate: NormalizedCandidate,
    cell: ExtractedCell,
    table: StatementTable,
    nature: PeriodNature | None,
) -> None:
    try:
        period = parse_column_period(
            cell.column_header,
            table.statement_type,
            title=" ".join(filter(None, (table.title, table.period_text))),
        )
    except AmbiguousPeriodError as exc:
        candidate.issues.append(error("ambiguous_period", str(exc)))
        return

    if nature in (None, PeriodNature.DURATION, PeriodNature.INSTANT):
        candidate.period_type = period.period_type
        candidate.period_start = period.start
        candidate.period_end = period.end
        if period.date_from_title:
            candidate.transformation.append(
                TransformationStep(
                    operation="period_date_from_title",
                    description=f"column '{cell.column_header}' gives only a year; "
                    f"month and day stated by the title, so the period ends "
                    f"{period.end.isoformat()}",
                )
            )
        if period.length_from_title:
            candidate.transformation.append(
                TransformationStep(
                    operation="period_length_from_title",
                    description=f"column '{cell.column_header}' gives only a date; "
                    f"{period.months}-month length stated by the title '{table.title}'",
                )
            )
        if period.months is not None:
            candidate.transformation.append(
                TransformationStep(
                    operation="derive_period_start",
                    description=(
                        f"{period.months}-month period ending {period.end.isoformat()} "
                        f"starts {period.start.isoformat() if period.start else '?'}"
                    ),
                )
            )
        return

    # Opening and closing balances printed in a duration column are balances
    # at a date, so they are stored as instants.
    if period.start is None:
        candidate.issues.append(
            error("ambiguous_period", "a balance in a cash flow column needs a dated period")
        )
        return
    candidate.period_type = PeriodType.INSTANT
    candidate.period_start = None
    if nature is PeriodNature.CLOSING_BALANCE:
        candidate.period_end = period.end
        description = f"closing balance of the period, at {period.end.isoformat()}"
    else:
        candidate.period_end = period.start - timedelta(days=1)
        description = (
            f"opening balance of the period starting {period.start.isoformat()}, "
            f"at {candidate.period_end.isoformat()}"
        )
    candidate.transformation.append(
        TransformationStep(operation="balance_as_instant", description=description)
    )


def document_scope_fallback(tables: Iterable[StatementTable]) -> ScopeFallback | None:
    """Unconsolidated, for the unlabelled statements of a document.

    A report that presents both sets and labels only the consolidated ones
    (as FFC's interim reports do) identifies the unlabelled set as the
    company's own statements (``scope_inferred``). A report that labels no
    statement consolidated presents one set, the company's own: a company
    without subsidiaries to consolidate (OGDC's and MARI's 2019 to 2024
    quarterlies) titles its statements without a scope (``scope_single_set``).
    Each inference needs the owner's acceptance or a reviewer.
    """
    tables = list(tables)
    if not tables:
        return None
    if any(table.statement_scope is StatementScope.CONSOLIDATED for table in tables):
        return ScopeFallback(
            StatementScope.UNCONSOLIDATED,
            "scope_inferred",
            "the same document presents separately labelled consolidated statements",
        )
    return ScopeFallback(
        StatementScope.UNCONSOLIDATED,
        "scope_single_set",
        "the document labels no statement consolidated, so its one set of statements is "
        "the company's own",
    )


def document_unit_fallback(
    tables: Iterable[StatementTable], reporting_currency: str | None
) -> UnitFallback | None:
    """The unit line every statement that has one declares, if they all agree.

    Some reports print a statement's unit line in a way the text layer loses
    (OGDC's 2019 balance sheet: "(Rupees '000)" is on the page but not in its
    text). When the document's other statements all declare the same currency
    and scale, that is the document's unit. Disagreeing or unreadable unit lines
    give nothing.
    """
    declared = [(table.page_number, text) for table in tables if (text := table.unit_text)]
    units = {
        parse_unit_declaration(text, assumed_currency=reporting_currency) for _, text in declared
    }
    if len(units) != 1 or None in units:
        return None
    return UnitFallback(
        unit_text=declared[0][1],
        pages=tuple(sorted({page for page, _ in declared})),
    )
