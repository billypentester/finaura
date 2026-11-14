"""Naming unlabelled balance-sheet totals.

The layout mirrors a real PSX filing; the figures are synthetic.
"""

from decimal import Decimal

from finura.extraction.types import ExtractedCell, StatementTable
from finura.financials.enums import ExtractionMethod, StatementScope, StatementType
from finura.normalization.normalizer import NormalizedCandidate, normalize_cell
from finura.normalization.subtotals import identify_subtotals
from finura.validation.reconciliation import CheckStatus, reconcile

MARCH = "March 31, 2026"
EQUITY = "EQUITY"
RESERVES = "Revenue reserves"
NCL = "NON - CURRENT LIABILITIES"
CL = "CURRENT LIABILITIES"
NCA = "NON - CURRENT ASSETS"
CA = "CURRENT ASSETS"

Row = tuple[int, str | None, str, str]
"""(panel, section, label, value)"""


def _table(
    rows: list[Row], statement_type: StatementType = StatementType.FINANCIAL_POSITION
) -> StatementTable:
    cells = tuple(
        ExtractedCell(
            page_number=7,
            table_reference="Synthetic statement of financial position",
            line_text=f"{label} {value}",
            label=label,
            note_reference=None,
            value_text=value,
            column_header=MARCH,
            confidence=None,
            panel=panel,
            section=section,
        )
        for panel, section, label, value in rows
    )
    return StatementTable(
        page_number=7,
        title="Condensed Interim Consolidated Statement of Financial Position",
        statement_type=statement_type,
        statement_scope=StatementScope.CONSOLIDATED,
        scope_evidence="consolidated",
        unit_text="(Rupees '000)",
        cells=cells,
    )


def _run(
    rows: list[Row], statement_type: StatementType = StatementType.FINANCIAL_POSITION
) -> list[NormalizedCandidate]:
    table = _table(rows, statement_type)
    candidates = [normalize_cell(c, table, method=ExtractionMethod.PDF_TABLE) for c in table.cells]
    identify_subtotals(table, candidates)
    return candidates


def _by_value(candidates: list[NormalizedCandidate], value: str) -> NormalizedCandidate:
    (found,) = [c for c in candidates if c.original_value == value]
    return found


# Left panel: equity with a nested reserves subtotal, an item printed between
# equity and liabilities, then both liability sections. Right panel: assets.
BALANCE_SHEET: list[Row] = [
    (0, EQUITY, "Share capital", "1,000"),
    (1, NCA, "Property, plant and equipment", "4,000"),
    (0, EQUITY, "Capital reserves", "500"),
    (1, NCA, "Long term investments", "1,500"),
    (0, RESERVES, "General reserves", "300"),
    (0, RESERVES, "Unappropriated profit", "2,700"),
    (0, RESERVES, "", "3,000"),
    (1, NCA, "", "5,500"),
    (0, RESERVES, "Non-controlling interest", "200"),
    (0, RESERVES, "", "4,700"),
    (0, RESERVES, "Share in revaluation reserve of associates - net", "50"),
    (0, NCL, "Long term borrowings - secured", "900"),
    (0, NCL, "Deferred tax liability", "350"),
    (0, NCL, "", "1,250"),
    (0, CL, "Trade and other payables", "1,800"),
    (1, CA, "Stock in trade", "1,000"),
    (0, CL, "Short term borrowings - secured", "500"),
    (1, CA, "Cash and bank balances", "1,800"),
    (0, CL, "", "2,300"),
    (1, CA, "", "2,800"),
    (0, CL, "TOTAL EQUITY AND LIABILITIES", "8,300"),
    (1, CA, "TOTAL ASSETS", "8,300"),
]


def test_unlabelled_section_totals_are_named_from_their_heading() -> None:
    candidates = _run(BALANCE_SHEET)
    named = {
        c.original_value: c.concept for c in candidates if c.mapping_method == "subtotal_arithmetic"
    }
    assert named == {
        "4,700": "total_equity",
        "1,250": "total_non_current_liabilities",
        "2,300": "total_current_liabilities",
        "5,500": "total_non_current_assets",
        "2,800": "total_current_assets",
    }
    equity = _by_value(candidates, "4,700")
    assert equity.normalized_value == Decimal(4_700_000)
    assert equity.original_label == "[no label] total under 'EQUITY'"
    assert {i.code for i in equity.issues} == {"subtotal_inferred"}
    assert "4 rows above it" in equity.issues[0].message  # reserves count once, as their total
    assert equity.transformation[-1].operation == "identify_subtotal"


def test_a_nested_total_without_a_known_heading_stays_unmapped() -> None:
    reserves = _by_value(_run(BALANCE_SHEET), "3,000")
    assert reserves.concept is None  # "Total revenue reserves" is not a section total
    assert "unmapped_label" in {i.code for i in reserves.issues}


def test_reconciliation_flags_an_item_outside_the_sections_as_a_warning() -> None:
    results = {r.check: r for r in reconcile(_run(BALANCE_SHEET))}
    assert results["assets_sections"].status is CheckStatus.PASSED
    outside = results["equity_and_liabilities_sections"]
    assert outside.status is CheckStatus.FAILED  # the 50 printed between equity and liabilities
    assert outside.difference == Decimal(50_000)
    assert outside.severity.value == "warning"


def test_a_figure_that_does_not_add_up_is_never_named() -> None:
    rows: list[Row] = [
        (0, NCL, "Long term borrowings - secured", "900"),
        (0, NCL, "Deferred tax liability", "350"),
        (0, NCL, "", "1,260"),  # misread by more than the rounding tolerance
    ]
    total = _by_value(_run(rows), "1,260")
    assert total.concept is None
    assert "unmapped_label" in {i.code for i in total.issues}


def test_rounding_of_printed_figures_is_tolerated() -> None:
    rows: list[Row] = [
        (0, NCL, "Long term borrowings - secured", "900"),
        (0, NCL, "Deferred tax liability", "350"),
        (0, NCL, "", "1,251"),  # each figure is rounded to the nearest thousand
    ]
    assert _by_value(_run(rows), "1,251").concept == "total_non_current_liabilities"


def test_a_single_row_is_not_a_total() -> None:
    rows: list[Row] = [(0, NCL, "Long term borrowings - secured", "900"), (0, NCL, "", "900")]
    unlabelled = [c for c in _run(rows) if not c.original_label]
    assert [c.concept for c in unlabelled] == [None]


def test_side_totals_are_never_inferred_from_a_heading() -> None:
    rows: list[Row] = [
        (0, "EQUITY AND LIABILITIES", "Share capital", "1,000"),
        (0, "EQUITY AND LIABILITIES", "Capital reserves", "500"),
        (0, "EQUITY AND LIABILITIES", "", "1,500"),
    ]
    assert _by_value(_run(rows), "1,500").concept is None


def test_panels_and_columns_are_kept_apart() -> None:
    rows: list[Row] = [
        (0, NCL, "Long term borrowings - secured", "900"),
        (1, NCA, "Long term investments", "350"),
        (0, NCL, "", "1,250"),  # 900 + 350 adds up only across panels
    ]
    assert _by_value(_run(rows), "1,250").concept is None


def test_other_statements_are_left_alone() -> None:
    rows: list[Row] = [
        (0, "Revenue", "Revenue", "900"),
        (0, "Revenue", "Other income", "350"),
        (0, None, "", "1,250"),
    ]
    assert _by_value(_run(rows, StatementType.PROFIT_OR_LOSS), "1,250").concept is None


# The other common layout (OGDC-style): equity and liabilities on the left, assets on
# the right, a fixed-assets subtotal inside non-current assets, and both side totals
# printed bare on the last line.
SIDE_BY_SIDE: list[Row] = [
    (0, "SHARE CAPITAL AND RESERVES", "Share capital", "1,000"),
    (1, NCA, "Property, plant and equipment", "2,000"),
    (1, NCA, "Development and production assets", "1,500"),
    (0, "SHARE CAPITAL AND RESERVES", "Unappropriated profit", "3,000"),
    (0, "SHARE CAPITAL AND RESERVES", "", "4,000"),
    (1, NCA, "", "3,500"),  # fixed assets: a partial sum of the section
    (1, NCA, "Long term investments", "500"),
    (1, NCA, "", "4,000"),
    (0, NCL, "Deferred taxation", "700"),
    (0, NCL, "Provision for decommissioning cost", "300"),
    (0, NCL, "", "1,000"),
    (1, CA, "Trade debts", "1,800"),
    (0, CL, "Trade and other payables", "1,200"),
    (1, CA, "Cash and bank balances", "500"),
    (0, CL, "Unpaid dividend", "100"),
    (0, CL, "", "1,300"),
    (1, CA, "", "2,300"),
    (0, CL, "TOTAL LIABILITIES", "2,300"),
    (0, CL, "", "6,300"),
    (1, CA, "", "6,300"),
]


def test_only_the_outer_of_two_totals_of_one_section_is_named() -> None:
    candidates = _run(SIDE_BY_SIDE)
    assert _by_value(candidates, "3,500").concept is None
    assert "unmapped_label" in {i.code for i in _by_value(candidates, "3,500").issues}
    four_thousands = {c.concept for c in candidates if c.original_value == "4,000"}
    assert four_thousands == {"total_equity", "total_non_current_assets"}


def test_side_totals_are_named_from_the_section_totals_they_add_up() -> None:
    candidates = _run(SIDE_BY_SIDE)
    named = sorted(
        (c.original_value, c.concept)
        for c in candidates
        if c.mapping_method == "subtotal_arithmetic"
    )
    assert named == [
        ("1,000", "total_non_current_liabilities"),
        ("1,300", "total_current_liabilities"),
        ("2,300", "total_current_assets"),
        ("4,000", "total_equity"),
        ("4,000", "total_non_current_assets"),
        ("6,300", "total_assets"),
        ("6,300", "total_equity_and_liabilities"),
    ]
    assets = [c for c in candidates if c.concept == "total_assets"]
    assert assets[0].original_label == "[no label] total assets"
    assert "total_non_current_assets + total_current_assets" in assets[0].issues[-1].message
    results = {r.check: r.status for r in reconcile(candidates)}
    assert results["balance_sheet_totals"] is CheckStatus.PASSED
    assert results["balance_sheet_components"] is CheckStatus.PASSED


def test_liabilities_sections_add_up_to_total_liabilities() -> None:
    rows: list[Row] = [
        (0, NCL, "Deferred taxation", "700"),
        (0, NCL, "Provision for decommissioning cost", "300"),
        (0, NCL, "", "1,000"),
        (0, CL, "Trade and other payables", "1,200"),
        (0, CL, "Unpaid dividend", "100"),
        (0, CL, "", "1,300"),
        (0, CL, "", "2,300"),
    ]
    assert _by_value(_run(rows), "2,300").concept == "total_liabilities"


def test_a_sum_of_sections_that_proves_no_total_stays_unmapped() -> None:
    rows: list[Row] = [
        (0, EQUITY, "Share capital", "1,000"),
        (0, EQUITY, "Unappropriated profit", "3,000"),
        (0, EQUITY, "", "4,000"),
        (0, NCL, "Deferred taxation", "700"),
        (0, NCL, "Provision for decommissioning cost", "300"),
        (0, NCL, "", "1,000"),
        (0, NCL, "", "5,000"),  # equity + non-current liabilities is no line item
    ]
    assert _by_value(_run(rows), "5,000").concept is None
