"""Reading a PDF into pages, original text and statement tables.

These functions run inside ``extraction.isolation`` because PDFs are untrusted
input: a malformed or hostile file must not be able to hang or exhaust the API
process.
"""

import logging
from pathlib import Path

import pdfplumber
from pdfminer.pdfdocument import PDFEncryptionError, PDFPasswordIncorrect
from pdfplumber.page import Page
from pdfplumber.pdf import PDF
from pdfplumber.utils.exceptions import PdfminerException

from finura.extraction.layout import parse_statement_tables
from finura.extraction.ocr import OcrError, ocr_page
from finura.extraction.types import (
    ExtractedDocument,
    ExtractedPage,
    ExtractionFailure,
    ExtractionRequest,
    TextSource,
    Word,
)

logger = logging.getLogger(__name__)

MIN_TEXT_CHARACTERS = 20
"""Pages with fewer non-whitespace characters are treated as having no usable text."""


def _open(path: Path) -> PDF:
    try:
        return pdfplumber.open(path)
    except PdfminerException as exc:
        cause = exc.args[0] if exc.args else None
        if isinstance(cause, PDFPasswordIncorrect | PDFEncryptionError):
            raise ExtractionFailure(
                "encrypted_pdf", "The PDF is password-protected and cannot be read."
            ) from exc
        raise ExtractionFailure(
            "malformed_pdf", "The file is not a readable PDF document."
        ) from exc


def count_pages(path: Path) -> int:
    """Open the PDF and return its page count, failing on encrypted or malformed files."""
    with _open(path) as pdf:
        try:
            count = len(pdf.pages)
        except Exception as exc:
            raise ExtractionFailure(
                "malformed_pdf", "The file is not a readable PDF document."
            ) from exc
    if count == 0:
        raise ExtractionFailure("empty_pdf", "The PDF has no pages.")
    return count


def extract_document(request: ExtractionRequest) -> ExtractedDocument:
    with _open(request.path) as pdf:
        page_count = len(pdf.pages)
        if page_count > request.max_pages:
            raise ExtractionFailure(
                "too_many_pages",
                f"The PDF has {page_count} pages; the limit is {request.max_pages}.",
            )
        pages = []
        for page in pdf.pages:
            try:
                pages.append(_extract_page(page, request))
            finally:
                page.close()

    unread = [p.page_number for p in pages if p.needs_ocr and p.text_source is TextSource.NONE]
    warnings: list[str] = []
    if unread:
        reason = "OCR is disabled" if request.ocr is None else "OCR did not produce text"
        warnings.append(
            f"{len(unread)} page(s) have insufficient extractable text and were not read "
            f"({reason}): {', '.join(map(str, unread))}"
        )
    for page_result in pages:
        warnings.extend(page_result.warnings)
    return ExtractedDocument(page_count=page_count, pages=tuple(pages), warnings=tuple(warnings))


def _extract_page(page: Page, request: ExtractionRequest) -> ExtractedPage:
    number = page.page_number
    warnings: list[str] = []
    try:
        text = page.extract_text() or ""
        words = [
            Word(
                text=raw["text"],
                x0=float(raw["x0"]),
                x1=float(raw["x1"]),
                top=float(raw["top"]),
                bottom=float(raw["bottom"]),
            )
            for raw in page.extract_words(keep_blank_chars=False)
        ]
    except Exception:
        logger.warning("text extraction failed", extra={"page": number}, exc_info=True)
        warnings.append(f"page {number}: text extraction failed")
        text, words = "", []

    if sum(not c.isspace() for c in text) >= MIN_TEXT_CHARACTERS:
        return _page(
            number=number,
            text=text,
            source=TextSource.PDF_TEXT,
            words=words,
            ocr_confidence=None,
            warnings=warnings,
            needs_ocr=False,
        )

    if request.ocr is None:
        return _unread_page(number, text, warnings)
    try:
        result = ocr_page(page, request.ocr)
    except OcrError as exc:
        warnings.append(f"page {number}: {exc}")
        return _unread_page(number, text, warnings)
    warnings.append(
        f"page {number}: text was read by OCR (mean confidence {result.confidence:.2f})"
    )
    return _page(
        number=number,
        text=result.text,
        source=TextSource.OCR,
        words=list(result.words),
        ocr_confidence=result.confidence,
        warnings=warnings,
        needs_ocr=True,
    )


def _unread_page(number: int, text: str, warnings: list[str]) -> ExtractedPage:
    return _page(
        number=number,
        text=text,
        source=TextSource.NONE,
        words=[],
        ocr_confidence=None,
        warnings=warnings,
        needs_ocr=True,
    )


def _page(
    *,
    number: int,
    text: str,
    source: TextSource,
    words: list[Word],
    ocr_confidence: float | None,
    warnings: list[str],
    needs_ocr: bool,
) -> ExtractedPage:
    tables = tuple(parse_statement_tables(number, words)) if words else ()
    table_warnings = [w for table in tables for w in table.warnings]
    return ExtractedPage(
        page_number=number,
        text=text,
        text_source=source,
        needs_ocr=needs_ocr,
        ocr_confidence=ocr_confidence,
        tables=tables,
        warnings=(*warnings, *table_warnings),
    )
