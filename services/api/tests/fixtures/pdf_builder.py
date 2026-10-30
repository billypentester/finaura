"""Builder for SYNTHETIC financial-statement PDFs used in tests.

Every page carries a "SYNTHETIC TEST DOCUMENT" banner and every figure is
invented. The layout imitates a typical PSX interim report: a label column,
a note column and right-aligned value columns under period headings.
"""

import io
from dataclasses import dataclass, field
from pathlib import Path

import pypdfium2
from reportlab.lib.pagesizes import A4
from reportlab.lib.pdfencrypt import StandardEncryption
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

BANNER = "SYNTHETIC TEST DOCUMENT - NOT REAL FINANCIAL DATA"
SYNTHETIC_COMPANY_NAME = "Synthetic Fertilizer Company Limited"

PAGE_WIDTH, PAGE_HEIGHT = A4
LABEL_X = 40.0
NOTE_RIGHT = 265.0
COLUMN_RIGHTS = (335.0, 405.0, 475.0, 545.0)
FONT = "Helvetica"
BOLD = "Helvetica-Bold"
SIZE = 9.0
LINE = 14.0


@dataclass(frozen=True)
class Row:
    label: str
    values: tuple[str, ...] = ()
    note: str | None = None


@dataclass(frozen=True)
class GroupHeader:
    text: str
    first_column: int
    last_column: int


@dataclass(frozen=True)
class Statement:
    title: str
    rows: tuple[Row, ...]
    column_headers: tuple[tuple[str, ...], ...]
    """Per value column, the header lines printed above it (top to bottom)."""
    group_headers: tuple[GroupHeader, ...] = ()
    unit_line: str | None = "Rupees in thousand"
    note_header: bool = True
    company_line: str | None = SYNTHETIC_COMPANY_NAME


@dataclass(frozen=True)
class Page:
    statements: tuple[Statement, ...] = ()
    free_text: tuple[str, ...] = ()
    scanned: bool = False
    """Render the page as an image with no text layer (as a scanner would)."""


@dataclass
class _Cursor:
    y: float = PAGE_HEIGHT - 50


@dataclass(frozen=True)
class Document:
    pages: tuple[Page, ...]
    password: str | None = None
    extra_metadata: dict[str, str] = field(default_factory=dict)


def _draw_right(canvas: Canvas, right: float, y: float, text: str) -> None:
    canvas.drawRightString(right, y, text)


def _draw_statement(canvas: Canvas, statement: Statement, cursor: _Cursor) -> None:
    canvas.setFont(BOLD, SIZE + 1)
    if statement.company_line:
        canvas.drawString(LABEL_X, cursor.y, statement.company_line)
        cursor.y -= LINE
    canvas.drawString(LABEL_X, cursor.y, statement.title)
    cursor.y -= LINE * 1.5
    canvas.setFont(FONT, SIZE)

    if statement.unit_line:
        canvas.drawCentredString(
            (COLUMN_RIGHTS[0] - 50 + COLUMN_RIGHTS[-1]) / 2, cursor.y, statement.unit_line
        )
        cursor.y -= LINE
    for group in statement.group_headers:
        left = COLUMN_RIGHTS[group.first_column] - 50
        right = COLUMN_RIGHTS[group.last_column]
        canvas.drawCentredString((left + right) / 2, cursor.y, group.text)
    if statement.group_headers:
        cursor.y -= LINE
    depth = max((len(h) for h in statement.column_headers), default=0)
    for level in range(depth):
        if statement.note_header and level == depth - 1:
            _draw_right(canvas, NOTE_RIGHT, cursor.y, "Note")
        for column, header in enumerate(statement.column_headers):
            offset = depth - len(header)
            if level >= offset:
                _draw_right(canvas, COLUMN_RIGHTS[column], cursor.y, header[level - offset])
        cursor.y -= LINE
    cursor.y -= LINE * 0.5

    for row in statement.rows:
        canvas.drawString(LABEL_X, cursor.y, row.label)
        if row.note:
            _draw_right(canvas, NOTE_RIGHT, cursor.y, row.note)
        for column, value in enumerate(row.values):
            _draw_right(canvas, COLUMN_RIGHTS[column], cursor.y, value)
        cursor.y -= LINE
    cursor.y -= LINE


def _draw_page(canvas: Canvas, page: Page) -> None:
    cursor = _Cursor()
    for statement in page.statements:
        _draw_statement(canvas, statement, cursor)
    canvas.setFont(FONT, SIZE)
    for text in page.free_text:
        canvas.drawString(LABEL_X, cursor.y, text)
        cursor.y -= LINE
    canvas.setFont(FONT, 7)
    canvas.drawString(LABEL_X, 30, BANNER)


def _render_scanned(page: Page) -> bytes:
    """Draw the page normally, then rasterize it so no text layer remains."""
    buffer = io.BytesIO()
    canvas = Canvas(buffer, pagesize=A4, invariant=True)
    _draw_page(canvas, page)
    canvas.save()
    pdf = pypdfium2.PdfDocument(buffer.getvalue())
    image = pdf[0].render(scale=300 / 72).to_pil()
    png = io.BytesIO()
    image.save(png, format="PNG")
    return png.getvalue()


def build_pdf(document: Document, path: Path) -> Path:
    encrypt = StandardEncryption(document.password) if document.password else None
    canvas = Canvas(str(path), pagesize=A4, invariant=True, encrypt=encrypt)
    canvas.setTitle("Synthetic test document")
    for page in document.pages:
        if page.scanned:
            image = ImageReader(io.BytesIO(_render_scanned(page)))
            canvas.drawImage(image, 0, 0, width=PAGE_WIDTH, height=PAGE_HEIGHT)
        else:
            _draw_page(canvas, page)
        canvas.showPage()
    canvas.save()
    return path
