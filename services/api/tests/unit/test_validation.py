"""Normalization and validation of extracted cells (no database, no PDFs)."""

import uuid
from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from finura.extraction.types import ExtractedCell, StatementTable
from finura.financials.enums import (
    ExtractionMethod,
    FactUnit,
    PeriodType,
    StatementScope,
    StatementType,
)
from finura.normalization.normalizer import (
    NormalizedCandidate,
    ScopeFallback,
    UnitFallback,
    document_scope_fallback,
    document_unit_fallback,
    normalize_cell,
)
from finura.validation.candidates import DocumentContext, validate_batch
from finura.validation.issues import Severity
from finura.validation.reconciliation import CheckStatus

QUARTER = "Quarter ended September 30, 2025"
NINE_MONTHS = "Nine months ended September 30, 2025"


def _table(
    statement_type: StatementType = StatementType.PROFIT_OR_LOSS,
    *,
    scope: StatementScope | None = StatementScope.UNCONSOLIDATED,
    unit_text: str | None = "Rupees in thousand",
    page: int = 3,
) -> StatementTable:
    return StatementTable(
        page_number=page,
        title="Condensed Interim Unconsolidated Statement (synthetic)",
        statement_type=statement_type,
        statement_scope=scope,
        scope_evidence="unconsolidated" if scope else None,
        unit_text=unit_text,
        cells=(),
    )


def _cell(label: str, value: str, header: str = QUARTER, *, page: int = 3) -> ExtractedCell:
    return ExtractedCell(
        page_number=page,
        table_reference="Synthetic statement",
        line_text=f"{label} {value}",
        label=label,
        note_reference=None,
        value_text=value,
        column_header=header,
        confidence=None,
    )


def _normalize(
    label: str,
    value: str,
    header: str = QUARTER,
    table: StatementTable | None = None,
    method: ExtractionMethod = ExtractionMethod.PDF_TABLE,
) -> NormalizedCandidate:
    return normalize_cell(_cell(label, value, header), table or _table(), method=method)


def _codes(candidate: NormalizedCandidate) -> set[str]:
    return {issue.code for issue in candidate.issues}


CONTEXT = DocumentContext(
    company_id=uuid.uuid4(),
    document_id=uuid.uuid4(),
    fiscal_year_end_month=12,
    reporting_period_end=date(2025, 9, 30),
    company_identity_confirmed=True,
)


# --- normalization ----------------------------------------------------------


def test_clean_value_is_fully_normalized() -> None:
    candidate = _normalize("Turnover - net", "40,000")
    assert candidate.issues == []
    assert candidate.concept == "revenue"
    assert candidate.normalized_value == Decimal(40_000_000)
    assert (candidate.currency, candidate.original_scale) == ("PKR", Decimal(1000))
    assert (candidate.period_type, candidate.period_start, candidate.period_end) == (
        PeriodType.QUARTER,
        date(2025, 7, 1),
        date(2025, 9, 30),
    )
    assert [s.operation for s in candidate.transformation] == [
        "remove_thousands_separators",
        "apply_scale",
        "derive_period_start",
    ]


def test_quarter_and_cumulative_values_are_different_periods() -> None:
    quarter = _normalize("Turnover - net", "40,000", QUARTER)
    cumulative = _normalize("Turnover - net", "120,000", NINE_MONTHS)
    assert quarter.period_type is PeriodType.QUARTER
    assert cumulative.period_type is PeriodType.YEAR_TO_DATE
    assert quarter.identity() != cumulative.identity()


def test_missing_unit_blocks_the_value() -> None:
    candidate = _normalize("Turnover - net", "40,000", table=_table(unit_text=None))
    assert "missing_unit" in _codes(candidate)
    assert candidate.normalized_value is None
    assert candidate.currency is None


def test_per_share_value_needs_its_own_unit() -> None:
    # The table's thousands do not apply to EPS; without "(Rupees)" on the row it is unknown.
    candidate = _normalize("Earnings per share - basic and diluted", "5.50")
    assert "missing_unit" in _codes(candidate)
    labelled = _normalize("Earnings per share - basic and diluted (Rupees)", "5.50")
    assert labelled.issues == []
    assert labelled.unit is FactUnit.MONETARY_PER_SHARE
    assert labelled.normalized_value == Decimal("5.50")


def test_unknown_scope_blocks_the_value() -> None:
    candidate = _normalize("Turnover - net", "40,000", table=_table(scope=None))
    assert "ambiguous_scope" in _codes(candidate)
    assert candidate.statement_scope is None


def test_ambiguous_period_blocks_the_value() -> None:
    candidate = _normalize("Turnover - net", "40,000", "September 30, 2025")
    assert "ambiguous_period" in _codes(candidate)
    assert candidate.period_end is None


def test_unmapped_label_keeps_the_evidence() -> None:
    candidate = _normalize(
        "Investment in Synthetic Subsidiary Limited",
        "(15,000)",
        NINE_MONTHS,
        table=_table(StatementType.CASH_FLOWS),
    )
    assert "unmapped_label" in _codes(candidate)
    assert candidate.concept is None
    assert candidate.original_value == "(15,000)"
    assert candidate.normalized_value == Decimal(-15_000_000)


def test_outflow_printed_positive_is_sign_ambiguous() -> None:
    table = _table(StatementType.CASH_FLOWS)
    positive = _normalize("Net cash used in investing activities", "15,000", NINE_MONTHS, table)
    negative = _normalize("Net cash used in investing activities", "(15,000)", NINE_MONTHS, table)
    assert "sign_ambiguous" in _codes(positive)
    assert negative.issues == []
    assert negative.normalized_value == Decimal(-15_000_000)


def test_revenue_printed_negative_is_sign_ambiguous() -> None:
    # OCR can pair a revenue label with the expense figures of the next line.
    negative = _normalize("Revenue", "(16,090)", NINE_MONTHS)
    positive = _normalize("Revenue", "16,090", NINE_MONTHS)
    assert "sign_ambiguous" in _codes(negative)
    assert "sign_ambiguous" not in _codes(positive)


INFERRED = ScopeFallback(
    StatementScope.UNCONSOLIDATED,
    "scope_inferred",
    "the same document presents separately labelled consolidated statements",
)


def test_missing_scope_is_inferred_only_with_document_evidence() -> None:
    inferred = normalize_cell(
        _cell("Turnover - net", "40,000"),
        _table(scope=None),
        method=ExtractionMethod.PDF_TABLE,
        scope_fallback=INFERRED,
    )
    assert inferred.statement_scope is StatementScope.UNCONSOLIDATED
    issue = next(i for i in inferred.issues if i.code == "scope_inferred")
    assert issue.severity is Severity.WARNING
    assert "infer_scope" in [s.operation for s in inferred.transformation]


def test_contradictory_scope_is_never_inferred() -> None:
    candidate = normalize_cell(
        _cell("Turnover - net", "40,000"),
        replace(_table(scope=None), scope_evidence="heading mentions both"),
        method=ExtractionMethod.PDF_TABLE,
        scope_fallback=INFERRED,
    )
    assert "ambiguous_scope" in _codes(candidate)


def test_document_scope_fallback_names_its_evidence() -> None:
    unlabelled = _table(scope=None)
    labelled = _table(scope=StatementScope.CONSOLIDATED)
    beside_consolidated = document_scope_fallback([unlabelled, labelled])
    assert beside_consolidated is not None
    assert beside_consolidated.scope is StatementScope.UNCONSOLIDATED
    assert beside_consolidated.code == "scope_inferred"
    # A report with one set of statements and no scope anywhere: the company's own.
    single_set = document_scope_fallback([unlabelled, _table(StatementType.CASH_FLOWS, scope=None)])
    assert single_set is not None
    assert single_set.scope is StatementScope.UNCONSOLIDATED
    assert single_set.code == "scope_single_set"
    assert document_scope_fallback([]) is None


def test_single_set_scope_is_a_warning_of_its_own() -> None:
    fallback = document_scope_fallback([_table(scope=None)])
    candidate = normalize_cell(
        _cell("Turnover - net", "40,000"),
        _table(scope=None),
        method=ExtractionMethod.PDF_TABLE,
        scope_fallback=fallback,
    )
    assert candidate.statement_scope is StatementScope.UNCONSOLIDATED
    assert "scope_single_set" in _codes(candidate)
    assert "scope_inferred" not in _codes(candidate)
    assert "ambiguous_scope" not in _codes(candidate)


def test_document_unit_fallback_needs_every_declared_unit_to_agree() -> None:
    missing = _table(StatementType.FINANCIAL_POSITION, unit_text=None, page=7)
    loss = _table(unit_text="(Rupees '000)", page=9)
    cash = _table(StatementType.CASH_FLOWS, unit_text="Rupees in thousand", page=11)
    fallback = document_unit_fallback([missing, loss, cash], "PKR")
    assert fallback == UnitFallback(unit_text="(Rupees '000)", pages=(9, 11))
    millions = _table(StatementType.CASH_FLOWS, unit_text="Rupees in million", page=11)
    assert document_unit_fallback([missing, loss, millions], "PKR") is None
    assert document_unit_fallback([missing], "PKR") is None
    unreadable = _table(StatementType.CASH_FLOWS, unit_text="(see note 2)", page=11)
    assert document_unit_fallback([missing, loss, unreadable], "PKR") is None


def test_unit_is_borrowed_from_the_other_statements_with_a_warning() -> None:
    fallback = UnitFallback(unit_text="(Rupees '000)", pages=(9,))
    candidate = normalize_cell(
        _cell("Share capital", "43,009,284", "31 March 2019"),
        _table(StatementType.FINANCIAL_POSITION, unit_text=None, page=7),
        method=ExtractionMethod.PDF_TABLE,
        unit_fallback=fallback,
    )
    assert "missing_unit" not in _codes(candidate)
    issue = next(i for i in candidate.issues if i.code == "unit_inferred")
    assert issue.severity is Severity.WARNING
    assert candidate.normalized_value == Decimal(43_009_284_000)
    assert candidate.currency == "PKR"
    assert "infer_unit" in [s.operation for s in candidate.transformation]


def test_a_statement_with_its_own_unit_ignores_the_fallback() -> None:
    fallback = UnitFallback(unit_text="Rupees in million", pages=(9,))
    candidate = normalize_cell(
        _cell("Turnover - net", "40,000"),
        _table(),
        method=ExtractionMethod.PDF_TABLE,
        unit_fallback=fallback,
    )
    assert "unit_inferred" not in _codes(candidate)
    assert candidate.normalized_value == Decimal(40_000_000)


def test_cash_movement_includes_exchange_rate_effect() -> None:
    table = _table(StatementType.CASH_FLOWS)
    batch = [
        _normalize(
            "Cash and cash equivalents at beginning of the period", "45,000", NINE_MONTHS, table
        ),
        _normalize("Net decrease in cash and cash equivalents", "(5,000)", NINE_MONTHS, table),
        _normalize("Effect of exchange rate changes", "(200)", NINE_MONTHS, table),
        _normalize("Cash and cash equivalents at end of the period", "39,800", NINE_MONTHS, table),
    ]
    (result,) = validate_batch(batch, CONTEXT)
    assert result.status is CheckStatus.PASSED
    assert "exchange rate" in result.description


def test_invalid_number_is_flagged() -> None:
    candidate = _normalize("Turnover - net", "1,23,456")
    assert "invalid_number" in _codes(candidate)
    assert candidate.normalized_value is None


def test_dash_is_a_warning() -> None:
    candidate = _normalize("Other income", "-")
    assert candidate.normalized_value == 0
    issue = next(i for i in candidate.issues if i.code == "nil_value")
    assert issue.severity is Severity.WARNING


def test_ocr_values_carry_a_warning() -> None:
    cell = replace(_cell("Turnover - net", "40,000"), confidence=0.87)
    candidate = normalize_cell(cell, _table(), method=ExtractionMethod.OCR)
    assert candidate.extraction_confidence == Decimal("0.87")
    assert "ocr_value" in _codes(candidate)


def test_cash_balances_become_instants() -> None:
    table = _table(StatementType.CASH_FLOWS)
    opening = _normalize(
        "Cash and cash equivalents at beginning of the period", "45,000", NINE_MONTHS, table
    )
    closing = _normalize(
        "Cash and cash equivalents at end of the period", "50,000", NINE_MONTHS, table
    )
    assert (opening.period_type, opening.period_start, opening.period_end) == (
        PeriodType.INSTANT,
        None,
        date(2024, 12, 31),
    )
    assert (closing.period_type, closing.period_end) == (PeriodType.INSTANT, date(2025, 9, 30))


# --- batch validation -------------------------------------------------------


def test_clean_batch_has_no_issues() -> None:
    batch = [_normalize("Turnover - net", "40,000")]
    validate_batch(batch, CONTEXT)
    assert batch[0].issues == []


def test_missing_page_reference_blocks() -> None:
    candidate = _normalize("Turnover - net", "40,000")
    candidate.page_number = None
    validate_batch([candidate], CONTEXT)
    assert "missing_page_reference" in _codes(candidate)


def test_unconfirmed_company_identity_blocks_everything() -> None:
    batch = [_normalize("Turnover - net", "40,000"), _normalize("Cost of sales", "(25,000)")]
    validate_batch(batch, replace(CONTEXT, company_identity_confirmed=False))
    assert all("company_identity_unconfirmed" in _codes(c) for c in batch)


def test_period_after_the_documents_period_blocks() -> None:
    candidate = _normalize("Turnover - net", "40,000", "Quarter ended December 31, 2025")
    validate_batch([candidate], CONTEXT)
    assert "period_after_document_period" in _codes(candidate)


def test_cumulative_period_off_the_fiscal_year_is_a_warning() -> None:
    candidate = _normalize("Turnover - net", "120,000", NINE_MONTHS)
    validate_batch([candidate], replace(CONTEXT, fiscal_year_end_month=6))
    issue = next(i for i in candidate.issues if i.code == "fiscal_year_mismatch")
    assert issue.severity is Severity.WARNING


def test_same_value_read_twice_in_a_document_is_a_duplicate() -> None:
    first, second = _normalize("Turnover - net", "40,000"), _normalize("Sales - net", "40,000")
    validate_batch([first, second], CONTEXT)
    assert first.issues == []
    assert "duplicate_in_document" in _codes(second)


def test_balance_sheet_that_does_not_balance_blocks_its_totals() -> None:
    table = _table(StatementType.FINANCIAL_POSITION)
    header = "September 30, 2025"
    assets = _normalize("Total assets", "250,000", header, table)
    claims = _normalize("Total equity and liabilities", "240,000", header, table)
    other = _normalize("Share capital", "10,000", header, table)
    results = validate_batch([assets, claims, other], CONTEXT)
    (result,) = results
    assert result.status is CheckStatus.FAILED
    assert result.difference == Decimal(10_000_000)
    assert "reconciliation_failed" in _codes(assets)
    assert "reconciliation_failed" in _codes(claims)
    assert other.issues == []  # not part of the failed check


def test_balance_sheet_within_rounding_tolerance_passes() -> None:
    table = _table(StatementType.FINANCIAL_POSITION)
    header = "September 30, 2025"
    batch = [
        _normalize("Total assets", "250,001", header, table),
        _normalize("Total equity and liabilities", "250,000", header, table),
    ]
    (result,) = validate_batch(batch, CONTEXT)
    assert result.status is CheckStatus.PASSED


def test_gross_profit_mismatch_is_only_a_warning() -> None:
    batch = [
        _normalize("Turnover - net", "40,000"),
        _normalize("Cost of sales", "(25,000)"),
        _normalize("Gross profit", "14,000"),
    ]
    (result,) = validate_batch(batch, CONTEXT)
    assert result.status is CheckStatus.FAILED
    issues = [i for i in batch[2].issues if i.code == "reconciliation_failed"]
    assert [i.severity for i in issues] == [Severity.WARNING]


def test_cash_movement_reconciles() -> None:
    table = _table(StatementType.CASH_FLOWS)
    batch = [
        _normalize(
            "Cash and cash equivalents at beginning of the period", "45,000", NINE_MONTHS, table
        ),
        _normalize(
            "Net increase / (decrease) in cash and cash equivalents", "5,000", NINE_MONTHS, table
        ),
        _normalize("Cash and cash equivalents at end of the period", "51,000", NINE_MONTHS, table),
    ]
    (result,) = validate_batch(batch, CONTEXT)
    assert result.status is CheckStatus.FAILED
    assert all("reconciliation_failed" in _codes(c) for c in batch)


@pytest.mark.parametrize("severity_code", ["unmapped_label", "missing_unit"])
def test_fact_contract_is_not_checked_on_incomplete_candidates(severity_code: str) -> None:
    candidate = (
        _normalize("Mystery line", "1,000")
        if severity_code == "unmapped_label"
        else _normalize("Turnover - net", "1,000", table=_table(unit_text=None))
    )
    validate_batch([candidate], CONTEXT)
    assert "fact_contract_violation" not in _codes(candidate)
