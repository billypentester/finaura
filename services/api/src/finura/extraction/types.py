"""Extraction results.

Everything here describes what was *read* from a document. Nothing is
interpreted as a financial value yet: that is normalization's job.
All types are frozen dataclasses so they can cross the process boundary of
``extraction.isolation`` by pickling.
"""

from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

from finura.financials.enums import StatementScope, StatementType

EXTRACTOR_VERSION = "0.5.0"


class TextSource(StrEnum):
    PDF_TEXT = "pdf_text"
    OCR = "ocr"
    NONE = "none"


class ExtractionFailure(Exception):  # noqa: N818 - a failure outcome, not a programming error
    """The document as a whole could not be read. ``message`` is safe to show users."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(code, message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class Word:
    text: str
    x0: float
    x1: float
    top: float
    bottom: float
    confidence: float | None = None
    """OCR confidence in [0, 1]; ``None`` for embedded PDF text."""


@dataclass(frozen=True)
class OcrConfig:
    command: str
    language: str
    resolution: int = 300
    timeout_seconds: int = 120


@dataclass(frozen=True)
class ExtractionRequest:
    path: Path
    max_pages: int
    ocr: OcrConfig | None
    """``None`` disables OCR."""


@dataclass(frozen=True)
class ExtractedCell:
    """One value token in a statement table, with the evidence around it."""

    page_number: int
    table_reference: str
    line_text: str
    label: str
    note_reference: str | None
    value_text: str
    column_header: str
    confidence: float | None
    """Mean OCR confidence of the line; ``None`` for embedded PDF text."""
    panel: int = 0
    """Side of a two-panel statement (0 = left), as laid out on the page."""
    section: str | None = None
    """The section heading the row sits under, as printed (e.g. ``CURRENT ASSETS``)."""


@dataclass(frozen=True)
class StatementTable:
    page_number: int
    title: str
    statement_type: StatementType
    statement_scope: StatementScope | None
    scope_evidence: str | None
    unit_text: str | None
    """Unit/currency declaration as printed, e.g. ``Rupees in thousand``."""
    cells: tuple[ExtractedCell, ...]
    warnings: tuple[str, ...] = ()
    period_text: str | None = None
    """The heading's period line, e.g. ``FOR THE THREE MONTH PERIOD ENDED MARCH 31, 2026``."""


@dataclass(frozen=True)
class ExtractedPage:
    page_number: int
    text: str
    text_source: TextSource
    needs_ocr: bool
    ocr_confidence: float | None
    tables: tuple[StatementTable, ...] = ()
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class ExtractedDocument:
    page_count: int
    pages: tuple[ExtractedPage, ...]
    warnings: tuple[str, ...] = field(default=())
