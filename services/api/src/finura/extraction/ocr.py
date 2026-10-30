"""Optional OCR through the Tesseract command-line tool.

Used only for pages without enough embedded text (typically scanned pages).
The page is rendered with pypdfium2 (bundled with pdfplumber) and passed to
``tesseract`` as a PNG; word boxes come back as TSV and are converted to PDF
points so the same table parser handles OCR and embedded text.
"""

import csv
import io
import statistics
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from pdfplumber.page import Page

from finura.extraction.types import OcrConfig, Word

POINTS_PER_INCH = 72


class OcrError(Exception):
    """OCR could not run on a page. The message is safe to show users."""


@dataclass(frozen=True)
class OcrResult:
    words: tuple[Word, ...]
    text: str
    confidence: float
    """Mean word confidence in [0, 1]."""


def ocr_page(page: Page, config: OcrConfig) -> OcrResult:
    image = page.to_image(resolution=config.resolution).original
    with tempfile.TemporaryDirectory(prefix="finura-ocr-") as tmp:
        image_path = Path(tmp) / "page.png"
        image.save(image_path)
        try:
            completed = subprocess.run(  # noqa: S603 - fixed argv, no shell
                [
                    config.command,
                    str(image_path),
                    "stdout",
                    "-l",
                    config.language,
                    "--psm",
                    "6",
                    "tsv",
                ],
                capture_output=True,
                timeout=config.timeout_seconds,
                check=False,
            )
        except FileNotFoundError as exc:
            raise OcrError(f"OCR is enabled but '{config.command}' was not found") from exc
        except subprocess.TimeoutExpired as exc:
            raise OcrError(f"OCR timed out after {config.timeout_seconds}s") from exc
    if completed.returncode != 0:
        raise OcrError(f"OCR failed with exit code {completed.returncode}")
    return parse_tsv(completed.stdout.decode("utf-8", errors="replace"), config.resolution)


def parse_tsv(tsv: str, resolution: int) -> OcrResult:
    scale = POINTS_PER_INCH / resolution
    words: list[Word] = []
    lines: dict[tuple[str, str, str], list[str]] = {}
    for row in csv.DictReader(io.StringIO(tsv), delimiter="\t", quoting=csv.QUOTE_NONE):
        text = (row.get("text") or "").strip()
        confidence = float(row.get("conf") or -1)
        if row.get("level") != "5" or not text or confidence < 0:
            continue
        left, top = float(row["left"]), float(row["top"])
        width, height = float(row["width"]), float(row["height"])
        words.append(
            Word(
                text=text,
                x0=left * scale,
                x1=(left + width) * scale,
                top=top * scale,
                bottom=(top + height) * scale,
                confidence=confidence / 100,
            )
        )
        lines.setdefault((row["block_num"], row["par_num"], row["line_num"]), []).append(text)
    page_text = "\n".join(" ".join(parts) for parts in lines.values())
    mean = (
        statistics.fmean(w.confidence for w in words if w.confidence is not None) if words else 0.0
    )
    return OcrResult(words=tuple(words), text=page_text, confidence=mean)
