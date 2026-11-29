"""Recognising primary financial statements from their printed headings."""

import re

from finura.financials.enums import StatementScope, StatementType

# A heading line: optional qualifiers, the statement name, then an optional tail
# such as "(Unaudited)" or "for the nine months ended September 30, 2025".
_QUALIFIER = r"(?:(?:condensed|interim|unconsolidated|consolidated|standalone|separate)[\s-]+)*"
_STATEMENT_NAMES: tuple[tuple[str, StatementType], ...] = (
    (r"statement of profit or loss and other comprehensive income", StatementType.PROFIT_OR_LOSS),
    (r"statement of profit or loss", StatementType.PROFIT_OR_LOSS),
    (r"statement of profit and loss", StatementType.PROFIT_OR_LOSS),
    (r"profit and loss account", StatementType.PROFIT_OR_LOSS),
    (r"income statement", StatementType.PROFIT_OR_LOSS),
    (r"statement of (?:other )?comprehensive income", StatementType.COMPREHENSIVE_INCOME),
    (r"statement of financial position", StatementType.FINANCIAL_POSITION),
    (r"balance sheet", StatementType.FINANCIAL_POSITION),
    (r"statement of cash flows?", StatementType.CASH_FLOWS),
    (r"cash flow statement", StatementType.CASH_FLOWS),
    (r"statement of changes in equity", StatementType.CHANGES_IN_EQUITY),
)
_HEADING_PATTERNS = tuple(
    (re.compile(rf"^{_QUALIFIER}{name}\b(?P<tail>.*)$"), statement_type)
    for name, statement_type in _STATEMENT_NAMES
)
_MAX_TAIL_LENGTH = 70
_GROUPED_NUMBER = re.compile(r"\d{1,3}(?:,\d{3})+")
_DIGIT = re.compile(r"\d")
_PERIOD_PHRASE = re.compile(r"\b(?:ended|as at|as on|for the)\b")

_UNCONSOLIDATED = re.compile(r"\b(?:unconsolidated|un-consolidated|standalone|separate)\b")
_CONSOLIDATED = re.compile(r"(?<!un)(?<!un-)\bconsolidated\b")

# PDFs print "'000" with a straight quote, a typographic one (U+2018, U+2019) or a backtick.
_QUOTE = "['\u2018\u2019`]"
_UNIT_DECLARATION = re.compile(
    r"\(?\s*(?:amounts?\s+in\s+)?\b(?:rupees|rs|pkr)\b\.?\s*(?:in\s*)?"
    rf"(?:{_QUOTE}?\s*000{_QUOTE}?|thousands?|millions?|mn|billions?)?\s*\)?"
    # A scale without a currency: "(Amounts in thousand)".
    rf"|\(?\s*\bamounts?\s+in\s+(?:{_QUOTE}?\s*000{_QUOTE}?|thousands?|millions?|billions?)\b\)?",
    re.IGNORECASE,
)
_SCALED_UNIT = re.compile(r"000|thousand|million|\bmn\b|billion", re.IGNORECASE)


def classify_heading(line: str) -> StatementType | None:
    """Return the statement type if ``line`` is a statement heading.

    Requires the line to *be* a heading, not merely mention a statement, so
    sentences in notes ("... as reported in the statement of financial
    position") and table-of-contents entries with page numbers do not match.
    """
    text = " ".join(line.lower().split())
    for pattern, statement_type in _HEADING_PATTERNS:
        match = pattern.match(text)
        if match is None:
            continue
        tail = match.group("tail")
        if len(tail) > _MAX_TAIL_LENGTH or _GROUPED_NUMBER.search(tail):
            return None
        if _DIGIT.search(tail) and not _PERIOD_PHRASE.search(tail):
            return None  # e.g. a table-of-contents entry ending in a page number
        if tail.rstrip().endswith((".", ",")) and "ended" not in tail:
            return None
        return statement_type
    return None


def detect_scope(heading_text: str) -> tuple[StatementScope | None, str | None]:
    """Scope stated in the heading; ``(None, reason)`` when absent or contradictory."""
    text = heading_text.lower()
    unconsolidated = _UNCONSOLIDATED.search(text)
    consolidated = _CONSOLIDATED.search(text)
    if unconsolidated and consolidated:
        return None, "heading mentions both consolidated and unconsolidated"
    if unconsolidated:
        return StatementScope.UNCONSOLIDATED, unconsolidated.group(0)
    if consolidated:
        return StatementScope.CONSOLIDATED, consolidated.group(0)
    return None, None


def find_unit_declaration(lines: list[str]) -> str | None:
    """The first unit/currency declaration in the table heading, as printed.

    Only declarations that state a scale (thousand, million, '000) or stand on
    a line of their own count, so a word like "Rupees" inside a row label is
    not mistaken for the table's unit.
    """
    for line in lines:
        for match in _UNIT_DECLARATION.finditer(line):
            declaration = match.group(0).strip(" -")
            if not declaration:
                continue
            stands_alone = line.strip(" -()").lower() == declaration.strip("()").lower()
            if _SCALED_UNIT.search(declaration) or stands_alone:
                return declaration
    return None


def without_unit_declarations(text: str) -> str:
    """``text`` with unit declarations removed, so "(Rupees 000)" is not read as a value."""
    return _UNIT_DECLARATION.sub(
        lambda m: " " if _SCALED_UNIT.search(m.group(0)) else m.group(0), text
    )
