"""PDF extraction on SYNTHETIC documents (see tests/fixtures/pdf_builder.py)."""

import shutil
from dataclasses import replace
from pathlib import Path

import pytest

from finura.extraction.isolation import run_isolated
from finura.extraction.pdf import count_pages, extract_document
from finura.extraction.statements import (
    classify_heading,
    detect_scope,
    find_unit_declaration,
    without_unit_declarations,
)
from finura.extraction.types import (
    ExtractedDocument,
    ExtractionFailure,
    ExtractionRequest,
    OcrConfig,
    StatementTable,
    TextSource,
)
from finura.financials.enums import StatementScope, StatementType
from tests.fixtures import isolation_targets
from tests.fixtures.pdf_builder import BANNER, Document, Page, Statement, build_pdf
from tests.fixtures.synthetic_reports import (
    FINANCIAL_POSITION,
    PROFIT_OR_LOSS,
    consolidated,
    quarterly_report,
)

TESSERACT = shutil.which("tesseract")
MEMORY = 1024 * 1024 * 1024


def _extract(path: Path, *, ocr: bool = False, max_pages: int = 50) -> ExtractedDocument:
    config = OcrConfig(command="tesseract", language="eng") if ocr else None
    return extract_document(ExtractionRequest(path=path, max_pages=max_pages, ocr=config))


def _tables(document: ExtractedDocument) -> list[StatementTable]:
    return [table for page in document.pages for table in page.tables]


def _single_page(tmp_path: Path, *statements: Statement) -> list[StatementTable]:
    path = build_pdf(Document(pages=(Page(statements=statements),)), tmp_path / "page.pdf")
    return _tables(_extract(path))


# --- successful extraction --------------------------------------------------


@pytest.fixture
def report(tmp_path: Path) -> ExtractedDocument:
    return _extract(build_pdf(quarterly_report(), tmp_path / "report.pdf"))


def test_pages_and_original_text_are_preserved(report: ExtractedDocument) -> None:
    assert report.page_count == 4
    assert [p.page_number for p in report.pages] == [1, 2, 3, 4]
    assert all(p.text_source is TextSource.PDF_TEXT for p in report.pages)
    assert BANNER in report.pages[2].text
    assert "Turnover - net" in report.pages[2].text
    assert report.pages[0].tables == ()  # the cover page has no statement


def test_statements_are_recognised(report: ExtractedDocument) -> None:
    tables = _tables(report)
    assert [(t.page_number, t.statement_type) for t in tables] == [
        (2, StatementType.FINANCIAL_POSITION),
        (3, StatementType.PROFIT_OR_LOSS),
        (4, StatementType.CASH_FLOWS),
    ]
    assert all(t.statement_scope is StatementScope.UNCONSOLIDATED for t in tables)
    assert all(t.unit_text == "Rupees in thousand" for t in tables)


def test_each_value_keeps_its_page_label_and_column_heading(report: ExtractedDocument) -> None:
    profit_or_loss = _tables(report)[1]
    revenue = [c for c in profit_or_loss.cells if c.label == "Turnover - net"]
    assert [(c.value_text, c.column_header) for c in revenue] == [
        ("40,000", "Quarter ended September 30, 2025"),
        ("35,000", "Quarter ended September 30, 2024"),
        ("120,000", "Nine months ended September 30, 2025"),
        ("100,000", "Nine months ended September 30, 2024"),
    ]
    assert {c.page_number for c in revenue} == {3}
    assert {c.note_reference for c in revenue} == {"5"}
    assert all(c.line_text.startswith("Turnover - net 5 40,000") for c in revenue)


def test_note_references_are_not_values(report: ExtractedDocument) -> None:
    position = _tables(report)[0]
    ppe = [c for c in position.cells if c.label == "Property, plant and equipment"]
    assert [c.value_text for c in ppe] == ["150,000", "140,000"]
    assert {c.note_reference for c in ppe} == {"8"}


def test_section_headings_produce_no_values(report: ExtractedDocument) -> None:
    labels = {c.label for c in _tables(report)[0].cells}
    assert "ASSETS" not in labels
    assert "EQUITY AND LIABILITIES" not in labels


# --- scope and units --------------------------------------------------------


def test_consolidated_statement_scope(tmp_path: Path) -> None:
    (table,) = _single_page(tmp_path, consolidated(PROFIT_OR_LOSS))
    assert table.statement_scope is StatementScope.CONSOLIDATED


def test_statement_without_scope_is_not_guessed(tmp_path: Path) -> None:
    unscoped = replace(PROFIT_OR_LOSS, title="Condensed Interim Statement of Profit or Loss")
    (table,) = _single_page(tmp_path, unscoped)
    assert table.statement_scope is None


def test_contradictory_scope_is_not_guessed() -> None:
    scope, reason = detect_scope("Consolidated and unconsolidated statement of profit or loss")
    assert scope is None
    assert reason is not None
    assert "both" in reason


def test_missing_unit_declaration_is_reported_as_unknown(tmp_path: Path) -> None:
    (table,) = _single_page(tmp_path, replace(PROFIT_OR_LOSS, unit_line=None))
    assert table.unit_text is None
    assert table.cells  # values are still read, and normalization flags them


def test_two_statements_on_one_page_are_kept_apart(tmp_path: Path) -> None:
    tables = _single_page(tmp_path, FINANCIAL_POSITION, consolidated(FINANCIAL_POSITION))
    assert [t.statement_scope for t in tables] == [
        StatementScope.UNCONSOLIDATED,
        StatementScope.CONSOLIDATED,
    ]
    assert all(len(t.cells) == 18 for t in tables)


# --- pages that are not primary statements ----------------------------------


@pytest.mark.parametrize(
    "line",
    [
        "Condensed Interim Statement of Financial Position 4",  # table of contents
        "The statement of financial position shows the following.",
        "Notes to the Condensed Interim Financial Statements",
    ],
)
def test_non_headings_are_not_statements(line: str) -> None:
    assert classify_heading(line) is None


@pytest.mark.parametrize(
    ("line", "statement_type"),
    [
        (
            "Condensed Interim Unconsolidated Statement of Profit or Loss (Unaudited)",
            "profit_or_loss",
        ),
        ("Statement of Cash Flows for the nine months ended September 30, 2025", "cash_flows"),
        ("Unconsolidated Balance Sheet as at December 31, 2024", "financial_position"),
    ],
)
def test_headings_are_statements(line: str, statement_type: str) -> None:
    assert classify_heading(line) == StatementType(statement_type)


def test_statement_of_changes_in_equity_is_skipped_with_a_warning(tmp_path: Path) -> None:
    equity = replace(
        PROFIT_OR_LOSS, title="Condensed Interim Unconsolidated Statement of Changes in Equity"
    )
    (table,) = _single_page(tmp_path, equity)
    assert table.cells == ()
    assert "not extracted" in table.warnings[0]


# --- scanned pages and OCR --------------------------------------------------


def test_scanned_page_without_ocr_is_flagged_not_read(tmp_path: Path) -> None:
    path = build_pdf(
        Document(pages=(Page(statements=(PROFIT_OR_LOSS,), scanned=True),)), tmp_path / "s.pdf"
    )
    document = _extract(path, ocr=False)
    (page,) = document.pages
    assert page.needs_ocr
    assert page.text_source is TextSource.NONE
    assert page.tables == ()
    assert "OCR is disabled" in document.warnings[0]


def test_failed_ocr_is_a_warning_not_a_crash(tmp_path: Path) -> None:
    path = build_pdf(
        Document(pages=(Page(statements=(PROFIT_OR_LOSS,), scanned=True),)), tmp_path / "s.pdf"
    )
    request = ExtractionRequest(
        path=path, max_pages=5, ocr=OcrConfig(command="finura-missing-tesseract", language="eng")
    )
    (page,) = extract_document(request).pages
    assert page.text_source is TextSource.NONE
    assert any("was not found" in w for w in page.warnings)


@pytest.mark.skipif(TESSERACT is None, reason="tesseract is not installed")
def test_scanned_page_is_read_by_ocr_when_enabled(tmp_path: Path) -> None:
    path = build_pdf(
        Document(pages=(Page(statements=(PROFIT_OR_LOSS,), scanned=True),)), tmp_path / "s.pdf"
    )
    (page,) = _extract(path, ocr=True).pages
    assert page.text_source is TextSource.OCR
    assert page.ocr_confidence is not None
    assert 0 < page.ocr_confidence <= 1
    assert "Turnover" in page.text
    (table,) = page.tables
    revenue = [c for c in table.cells if c.label.startswith("Turnover")]
    assert revenue, "OCR text should still be parsed into statement rows"
    assert all(c.confidence is not None for c in revenue)


# --- unreadable documents ---------------------------------------------------


def test_corrupt_pdf_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "corrupt.pdf"
    path.write_bytes(b"%PDF-1.4\nthis is not a pdf body\n")
    with pytest.raises(ExtractionFailure) as raised:
        count_pages(path)
    assert raised.value.code == "malformed_pdf"


def test_truncated_pdf_is_refused(tmp_path: Path) -> None:
    good = build_pdf(quarterly_report(), tmp_path / "good.pdf").read_bytes()
    path = tmp_path / "truncated.pdf"
    path.write_bytes(good[: len(good) // 3])
    with pytest.raises(ExtractionFailure) as raised:
        _extract(path)
    assert raised.value.code == "malformed_pdf"


def test_encrypted_pdf_is_refused(tmp_path: Path) -> None:
    path = build_pdf(
        Document(pages=(Page(statements=(PROFIT_OR_LOSS,)),), password="secret"),
        tmp_path / "locked.pdf",
    )
    with pytest.raises(ExtractionFailure) as raised:
        count_pages(path)
    assert raised.value.code == "encrypted_pdf"


def test_page_limit_is_enforced(tmp_path: Path) -> None:
    path = build_pdf(quarterly_report(), tmp_path / "report.pdf")
    with pytest.raises(ExtractionFailure) as raised:
        _extract(path, max_pages=2)
    assert raised.value.code == "too_many_pages"


# --- process isolation ------------------------------------------------------


def test_isolated_call_returns_the_result() -> None:
    assert (
        run_isolated(isolation_targets.echo, 21, timeout_seconds=30, memory_limit_bytes=MEMORY)
        == 42
    )


def test_isolated_call_times_out() -> None:
    with pytest.raises(ExtractionFailure) as raised:
        run_isolated(
            isolation_targets.sleep_forever, None, timeout_seconds=1, memory_limit_bytes=MEMORY
        )
    assert raised.value.code == "extraction_timeout"


def test_crashed_child_is_reported() -> None:
    with pytest.raises(ExtractionFailure) as raised:
        run_isolated(isolation_targets.crash, None, timeout_seconds=30, memory_limit_bytes=MEMORY)
    assert raised.value.code == "extraction_crashed"


def test_memory_limit_is_enforced() -> None:
    with pytest.raises(ExtractionFailure) as raised:
        run_isolated(
            isolation_targets.allocate, 2048, timeout_seconds=30, memory_limit_bytes=MEMORY
        )
    assert raised.value.code == "extraction_memory_limit"


def test_expected_failures_keep_their_code() -> None:
    with pytest.raises(ExtractionFailure) as raised:
        run_isolated(
            isolation_targets.fail_cleanly, None, timeout_seconds=30, memory_limit_bytes=MEMORY
        )
    assert (raised.value.code, raised.value.message) == ("custom_code", "custom message")


def test_unexpected_errors_do_not_leak_details() -> None:
    with pytest.raises(ExtractionFailure) as raised:
        run_isolated(
            isolation_targets.fail_unexpectedly, None, timeout_seconds=30, memory_limit_bytes=MEMORY
        )
    assert raised.value.code == "extraction_error"
    assert "secret" not in raised.value.message


@pytest.mark.parametrize(
    "header",
    [
        "Un-audited September 30, 2025 (Rupees '000)",
        "Un-audited September 30, 2025 (Rupees \u2018000)",  # typographic quotes
        "Audited December 31, 2024 (Rupees \u2019000)",
        "(Amounts in \u2018000)",
    ],
)
def test_unit_declarations_with_any_quote_state_the_scale(header: str) -> None:
    declaration = find_unit_declaration([header])
    assert declaration is not None
    assert declaration.endswith("000)")
    assert "000" not in without_unit_declarations(header)
