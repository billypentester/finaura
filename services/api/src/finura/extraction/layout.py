"""Reading statement tables from positioned words.

Financial statements are laid out as a label column, an optional note column
and right-aligned value columns, with period headers above the values. This
module reconstructs that grid from word coordinates (embedded text or OCR):

1. group words into lines;
2. split the page at statement headings;
3. per statement: find where data rows start, cluster the right edges of
   trailing numbers into value columns, and attach the header text above each
   column;
4. emit one cell per value token with its row label and column header.

It never guesses: a value that cannot be tied to a column gets an empty
column header, and normalization flags it.
"""

import bisect
import itertools
import re
import statistics
from dataclasses import dataclass

from finura.extraction.statements import (
    classify_heading,
    detect_scope,
    find_unit_declaration,
    without_unit_declarations,
)
from finura.extraction.types import ExtractedCell, StatementTable, Word
from finura.financials.enums import StatementType

LINE_TOLERANCE = 3.0
"""Words whose tops differ by less than this (points) share a line."""
COLUMN_GAP = 12.0
"""Right edges further apart than this start a new value column."""
COLUMN_SNAP = 20.0
"""A value token belongs to a column if its right edge is this close to it."""
PHRASE_GAP = 8.0
"""Horizontal gap that separates two header phrases on one line."""
TOUCHING_GAP = 1.0
"""Fragments closer than this (points) were printed as one token."""
PANEL_SUPPORT = 3
"""Rows with label text between two columns needed to treat them as separate panels."""

_VALUE = re.compile(r"^\(?-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?\)?$")
_DASH = re.compile(r"^[-\u2013\u2014]+$")
_YEAR = re.compile(r"^\(?(?:19|20)\d{2}\)?$")
_CONTAINS_YEAR = re.compile(r"(?:19|20)\d{2}")
_NOTE_HEADER = re.compile(r"^notes?$", re.IGNORECASE)
_RULE = re.compile(r"-{5,}")
_PERIOD_LINE = re.compile(r"^\s*(?:for the\b.*\bended\b|as (?:at|on)\b)", re.IGNORECASE)
_PERIOD_HINT = re.compile(
    r"\b(?:ended|months?|quarter|year|audited|un-?audited|"
    r"jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\w*|\b(?:19|20)\d{2}\b",
    re.IGNORECASE,
)
_NOTE_REFERENCE = re.compile(r"^\d{1,2}(?:\.\d{1,2})*$")
_MONTH_WORD = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
# The day of a printed date ("30 September 2026", "September 30, 2026") is not a value.
_DAY_BEFORE_MONTH = re.compile(rf"\b\d{{1,2}}\s+(?={_MONTH_WORD}(?:\s|$))", re.IGNORECASE)
_DAY_AFTER_MONTH = re.compile(rf"\b({_MONTH_WORD})\s+\d{{1,2}}\b(?![,.]?\d)", re.IGNORECASE)
_STRAY_MARKS = frozenset({"="})
"""Glyphs printed between figures (FFC's "1,773,032 = 1,515,730") that are neither."""
_TABLE_END = re.compile(
    r"annexed notes|integral part of th|chief executive|chief financial officer|"
    r"^\s*director\s*$",
    re.IGNORECASE,
)
_PARSED_STATEMENTS = frozenset(
    {
        StatementType.FINANCIAL_POSITION,
        StatementType.PROFIT_OR_LOSS,
        StatementType.COMPREHENSIVE_INCOME,
        StatementType.CASH_FLOWS,
    }
)


@dataclass(frozen=True)
class Line:
    words: tuple[Word, ...]

    @property
    def text(self) -> str:
        return " ".join(word.text for word in self.words)

    @property
    def confidence(self) -> float | None:
        scores = [w.confidence for w in self.words if w.confidence is not None]
        return statistics.fmean(scores) if scores else None


def is_value_token(text: str) -> bool:
    return bool(_VALUE.match(text) or _DASH.match(text))


def group_lines(words: list[Word]) -> list[Line]:
    lines: list[list[Word]] = []
    for word in sorted(words, key=lambda w: (w.top, w.x0)):
        if lines and abs(word.top - lines[-1][0].top) <= LINE_TOLERANCE:
            lines[-1].append(word)
        else:
            lines.append([word])
    return [Line(_merge_touching(sorted(line, key=lambda w: w.x0))) for line in lines]


def _merge_touching(words: list[Word]) -> tuple[Word, ...]:
    """Join fragments printed with no gap between them into one token.

    Some PDFs draw a number's first digit (or an opening parenthesis) as a
    separate text object. Read separately, "95,293,909" becomes "9" and
    "5,293,909", and the second still looks like a valid number.
    """
    merged: list[Word] = []
    for word in words:
        previous = merged[-1] if merged else None
        if previous is not None and word.x0 - previous.x1 <= TOUCHING_GAP:
            scores = [c for c in (previous.confidence, word.confidence) if c is not None]
            merged[-1] = Word(
                text=previous.text + word.text,
                x0=previous.x0,
                x1=word.x1,
                top=min(previous.top, word.top),
                bottom=max(previous.bottom, word.bottom),
                confidence=min(scores) if scores else None,
            )
        else:
            merged.append(word)
    return tuple(merged)


def _split_tail(words: list[Word]) -> tuple[list[Word], list[Word]]:
    """Split words into leading label words and trailing value tokens."""
    index = len(words)
    while index > 0 and is_value_token(words[index - 1].text):
        index -= 1
    return words[:index], words[index:]


def _value_candidates(line: Line) -> list[Word]:
    """Value tokens of a line, excluding hyphens inside labels ("Turnover - net")."""
    words = line.words
    return [
        word
        for index, word in enumerate(words)
        if is_value_token(word.text)
        and not (
            _DASH.match(word.text)
            and index + 1 < len(words)
            and not is_value_token(words[index + 1].text)
        )
    ]


def _is_data_line(line: Line) -> bool:
    """A line with at least one value that is not a bare year, the day of a date or a
    unit declaration."""
    text = _DAY_AFTER_MONTH.sub(r"\1", _DAY_BEFORE_MONTH.sub("", line.text))
    stripped = without_unit_declarations(text)
    # Dashes around a unit declaration ("----(Rupees '000)----") are a rule, not nil values.
    unit_line = stripped != text
    return any(
        is_value_token(t) and not _YEAR.match(t) and not (unit_line and _DASH.match(t))
        for t in stripped.split()
    )


@dataclass
class _Column:
    right: float
    left: float


def _panel_boundaries(data_lines: list[Line], columns: list[_Column]) -> list[float]:
    """X positions where a new label panel starts (e.g. a side-by-side balance sheet)."""
    boundaries: list[float] = []
    for left, right in itertools.pairwise(columns):
        rows_with_labels = sum(
            any(
                not is_value_token(w.text) and w.x0 > left.right + 2 and w.x1 < right.left - 2
                for w in line.words
            )
            for line in data_lines
        )
        if rows_with_labels >= PANEL_SUPPORT:
            boundaries.append(left.right + 2)
    return boundaries


def _split_panels(line: Line, boundaries: list[float]) -> list[list[Word]]:
    panels: list[list[Word]] = [[] for _ in range(len(boundaries) + 1)]
    for word in line.words:
        panels[bisect.bisect_left(boundaries, (word.x0 + word.x1) / 2)].append(word)
    return panels


def _phrases(line: Line) -> list[list[Word]]:
    phrases: list[list[Word]] = []
    for word in line.words:
        previous = phrases[-1][-1] if phrases else None
        # Two years in a row ("2026 2025") head different columns even when OCR
        # boxes leave almost no gap between them.
        adjacent_years = (
            previous is not None
            and _CONTAINS_YEAR.search(previous.text) is not None
            and _CONTAINS_YEAR.search(word.text) is not None
        )
        if previous is not None and word.x0 - previous.x1 <= PHRASE_GAP and not adjacent_years:
            phrases[-1].append(word)
        else:
            phrases.append([word])
    return phrases


def _cluster_columns(tokens: list[Word]) -> list[_Column]:
    edges = sorted(tokens, key=lambda w: w.x1)
    groups: list[list[Word]] = []
    for token in edges:
        if groups and token.x1 - groups[-1][-1].x1 <= COLUMN_GAP:
            groups[-1].append(token)
        else:
            groups.append([token])
    # A column needs support from at least two rows unless the table has only one,
    # and at least one real number: aligned hyphens in labels are not a column.
    minimum = 2 if len(tokens) > len(groups) else 1
    return [
        _Column(
            right=statistics.median(t.x1 for t in group),
            left=min(t.x0 for t in group),
        )
        for group in groups
        if len(group) >= minimum and any(not _DASH.match(t.text) for t in group)
    ]


def _nearest_column(token: Word, columns: list[_Column]) -> int | None:
    best: int | None = None
    best_distance = COLUMN_SNAP
    for index, column in enumerate(columns):
        distance = abs(token.x1 - column.right)
        if distance <= best_distance:
            best, best_distance = index, distance
    return best


def _column_headers(header_lines: list[Line], columns: list[_Column]) -> list[str]:
    headers: list[list[str]] = [[] for _ in columns]
    if not columns:
        return []
    table_left = min(c.left for c in columns)
    for line in header_lines:
        for phrase in _phrases(line):
            x0, x1 = phrase[0].x0, phrase[-1].x1
            text = " ".join(w.text for w in phrase)
            if x1 < table_left - PHRASE_GAP:
                continue  # left of the value columns: a label-area heading
            if find_unit_declaration([text]) == text.strip(" -") or _RULE.search(text):
                continue  # the table's unit line or a rule drawn with dashes, not a heading
            overlapping = [
                i for i, c in enumerate(columns) if x0 <= c.right + 2 and x1 >= c.left - 2
            ]
            if not overlapping and _PERIOD_HINT.search(text):
                # A group heading centred in the gap between two columns
                # ("Quarter ended") applies to the columns on either side.
                middle = (x0 + x1) / 2
                left = [i for i, c in enumerate(columns) if c.right < middle]
                right = [i for i, c in enumerate(columns) if c.left > middle]
                if left and right:
                    overlapping = [left[-1], right[0]]
            for index in overlapping:
                headers[index].append(text)
    return [" ".join(parts) for parts in headers]


def _segments(lines: list[Line]) -> list[tuple[int, StatementType]]:
    return [
        (index, statement_type)
        for index, line in enumerate(lines)
        if (statement_type := classify_heading(line.text)) is not None
    ]


def parse_statement_tables(page_number: int, words: list[Word]) -> list[StatementTable]:
    lines = group_lines(words)
    starts = _segments(lines)
    tables: list[StatementTable] = []
    for position, (start, statement_type) in enumerate(starts):
        end = starts[position + 1][0] if position + 1 < len(starts) else len(lines)
        # Company name and scope often sit on the lines just above the heading.
        context_start = max(starts[position - 1][0] + 1 if position else 0, start - 3)
        tables.append(
            _parse_segment(
                page_number,
                statement_type,
                above=lines[context_start:start],
                title=lines[start],
                body=lines[start + 1 : end],
            )
        )
    return tables


def _parse_segment(
    page_number: int,
    statement_type: StatementType,
    *,
    above: list[Line],
    title: Line,
    body: list[Line],
) -> StatementTable:
    warnings: list[str] = []
    first_data = next((i for i, line in enumerate(body) if _is_data_line(line)), len(body))
    header_lines = body[:first_data]
    data_lines: list[Line] = []
    for line in body[first_data:]:
        if _TABLE_END.search(line.text):
            break
        data_lines.append(line)

    heading_text = " ".join(line.text for line in [*above, title, *header_lines])
    scope, scope_evidence = detect_scope(heading_text)
    unit_text = find_unit_declaration([line.text for line in [title, *header_lines]])
    period_text = next(
        (line.text[:256] for line in header_lines if _PERIOD_LINE.match(line.text)), None
    )

    def table(cells: tuple[ExtractedCell, ...]) -> StatementTable:
        return StatementTable(
            page_number=page_number,
            title=title.text[:256],
            statement_type=statement_type,
            statement_scope=scope,
            scope_evidence=scope_evidence,
            unit_text=unit_text,
            cells=cells,
            warnings=tuple(warnings),
            period_text=period_text,
        )

    if statement_type not in _PARSED_STATEMENTS:
        warnings.append(
            f"page {page_number}: {statement_type.value.replace('_', ' ')} is not extracted "
            "in this version"
        )
        return table(())

    candidates = [w for line in data_lines for w in _value_candidates(line)]
    note_edges = _note_edges(header_lines, candidates)
    value_tokens = [w for w in candidates if not _is_note_reference(w, note_edges)]
    columns = _cluster_columns(value_tokens)
    if not columns:
        warnings.append(f"page {page_number}: no value columns found under '{title.text}'")
        return table(())

    # The "for the ... ended" subtitle describes the whole statement (see period_text),
    # not a column, even where it physically overlaps one.
    headers = _column_headers(
        [line for line in header_lines if not _PERIOD_LINE.match(line.text)], columns
    )
    boundaries = _panel_boundaries(data_lines, columns)
    cells: list[ExtractedCell] = []
    grid = _Grid(page_number, title, columns, headers, note_edges)
    panels = [_PanelState() for _ in range(len(boundaries) + 1)]
    for line in _headings_above_rows(header_lines):
        for panel, words in enumerate(_split_panels(line, boundaries)):
            if words:
                panels[panel].pending = " ".join(w.text for w in words)
    for line in data_lines:
        if not _is_data_line(line) and find_unit_declaration([line.text]):
            continue  # a repeated unit line, e.g. above a second panel
        for panel, words in enumerate(_split_panels(line, boundaries)):
            if words:
                cells.extend(_panel_cells(grid, words, panels[panel], panel))
    return table(tuple(cells))


@dataclass(frozen=True)
class _Grid:
    """What every row of one statement table shares."""

    page_number: int
    title: Line
    columns: list[_Column]
    headers: list[str]
    note_edges: tuple[float, ...]


def _headings_above_rows(header_lines: list[Line]) -> list[Line]:
    """Section headings printed after the unit line but before the first row ("EQUITY")."""
    unit_lines = [i for i, line in enumerate(header_lines) if find_unit_declaration([line.text])]
    return header_lines[unit_lines[-1] + 1 :] if unit_lines else []


@dataclass
class _PanelState:
    """What one panel has read so far."""

    pending: str | None = None
    """A line without values: a section heading or the first part of a wrapped label."""
    section: str | None = None
    """The heading the panel's rows currently sit under."""


def _panel_cells(
    grid: _Grid, words: list[Word], state: _PanelState, panel: int
) -> list[ExtractedCell]:
    """Cells of one row of one panel; updates the panel's pending label and section."""
    words = [w for w in words if w.text not in _STRAY_MARKS]
    label_words, tail = _split_tail(words)
    text = " ".join(w.text for w in words)
    if not tail:
        state.pending = text  # section heading or a label wrapped onto the next line
        return []
    label = " ".join(w.text for w in label_words)
    line_text = text
    pending = state.pending
    if pending is not None and not label:
        # Values printed on the line below their label.
        label = pending
        line_text = f"{pending} / {text}"
    elif pending is not None and label[:1].islower():
        # A label wrapped onto the next line ("Surplus on remeasurement of investments" /
        # "to fair value - net"): a continuation never starts with a capital.
        label = f"{pending} {label}"
        line_text = f"{pending} / {text}"
    elif pending is not None:
        # Not part of this row's label, so it was a heading for the rows below it.
        state.section = pending
    state.pending = None

    note_reference: str | None = None
    values: list[tuple[Word, int | None]] = []
    for token in tail:
        column = _nearest_column(token, grid.columns)
        if _is_note_reference(token, grid.note_edges):
            note_reference = token.text
        elif column is None and _DASH.match(token.text):
            continue  # a rule line under a total, not a nil value: nil dashes sit in a column
        else:
            values.append((token, column))
    scores = [w.confidence for w in words if w.confidence is not None]
    return [
        ExtractedCell(
            page_number=grid.page_number,
            table_reference=grid.title.text[:256],
            line_text=line_text,
            label=label,
            note_reference=note_reference,
            value_text=token.text,
            column_header=grid.headers[column] if column is not None else "",
            confidence=statistics.fmean(scores) if scores else None,
            panel=panel,
            section=state.section,
        )
        for token, column in values
    ]


def _note_edges(header_lines: list[Line], candidates: list[Word]) -> tuple[float, ...]:
    """Right edges of the note-reference columns.

    Each "Note" heading marks one (a side-by-side balance sheet has one per
    panel). So does a column of nothing but small reference numbers ("4", "17",
    "5.1") with value columns to its right, which covers headings drawn inside
    a rule ("N---o-t-e") or printed off the column.
    """
    edges = [
        word.x1 for line in header_lines for word in line.words if _NOTE_HEADER.match(word.text)
    ]
    columns = _cluster_columns(candidates)
    for index, column in enumerate(columns):
        members = [w for w in candidates if _nearest_column(w, [column]) is not None]
        if (
            index + 1 < len(columns)
            and members
            and all(_NOTE_REFERENCE.match(w.text) for w in members)
        ):
            edges.append(column.right)
    return tuple(edges)


def _is_note_reference(token: Word, note_edges: tuple[float, ...]) -> bool:
    """A small number printed in a note column refers to a note, not a value."""
    return bool(_NOTE_REFERENCE.match(token.text)) and any(
        abs(token.x1 - edge) <= COLUMN_SNAP for edge in note_edges
    )
