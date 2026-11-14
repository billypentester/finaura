"""Naming section totals printed without a label.

Balance sheets often print a section's total as a bare figure under a rule
line. Such a figure is named only when arithmetic proves what it is: it must
equal the sum of the rows directly above it in the same panel and column
(nested totals first replace the rows they add up), and the heading those
rows sit under must name a section total the taxonomy knows, such as
"NON - CURRENT LIABILITIES". When a later figure of the same section adds up
an earlier one (a fixed-assets subtotal inside non-current assets), only the
outer one is the section total. A figure that adds up the totals of different
sections is named only when its components prove it: non-current + current
liabilities = total liabilities; non-current + current assets = total assets;
equity + liabilities = total equity and liabilities. Nothing is inferred
from position or size alone, and every inferred mapping is a warning the
reviewer must acknowledge.
"""

from dataclasses import dataclass
from decimal import Decimal

from finura.extraction.types import StatementTable
from finura.financials.enums import StatementType
from finura.financials.schemas import TransformationStep
from finura.normalization.normalizer import NormalizedCandidate
from finura.normalization.taxonomy import CONCEPTS_BY_KEY, lookup
from finura.validation.issues import warning

MAPPING_METHOD = "subtotal_arithmetic"
SECTION_TOTALS = frozenset(
    {
        "total_equity",
        "total_liabilities",
        "total_non_current_assets",
        "total_current_assets",
        "total_non_current_liabilities",
        "total_current_liabilities",
    }
)
"""Totals a section heading may name. Side totals (total assets, total equity
and liabilities) are excluded: a heading such as "EQUITY AND LIABILITIES" can
sit directly above the equity rows, and its total would be the wrong one."""
COMBINED_TOTALS: dict[frozenset[str], str] = {
    frozenset({"total_non_current_liabilities", "total_current_liabilities"}): "total_liabilities",
    frozenset({"total_non_current_assets", "total_current_assets"}): "total_assets",
    frozenset({"total_equity", "total_liabilities"}): "total_equity_and_liabilities",
    frozenset(
        {"total_equity", "total_non_current_liabilities", "total_current_liabilities"}
    ): "total_equity_and_liabilities",
}
"""Totals of several sections, by the section totals that add up to them."""
MIN_COMPONENTS = 2


@dataclass(frozen=True)
class _Row:
    value: Decimal
    scale: Decimal
    section: str | None
    """Heading of the first printed row this item covers."""
    concept: str | None = None
    """The concept of a total: printed with its label, or inferred."""
    inferred: int | None = None
    """Position of the candidate whose name was inferred."""


@dataclass(frozen=True)
class _Name:
    concept: str
    label: str
    reason: str


def _components(rows: list[_Row], total: Decimal, scale: Decimal) -> int | None:
    """How many rows directly above add up to ``total``: the fewest that do."""
    running = Decimal(0)
    widest = scale
    for count, row in enumerate(reversed(rows), start=1):
        running += row.value
        widest = max(widest, row.scale)
        # Each printed figure is rounded to one unit of its scale.
        if count >= MIN_COMPONENTS and abs(running - total) <= widest * (count + 1):
            return count
    return None


def _section_total(section: str | None) -> str | None:
    if section is None:
        return None
    concept = lookup(StatementType.FINANCIAL_POSITION, f"total {section}")
    return concept.key if concept is not None and concept.key in SECTION_TOTALS else None


def _infer(covered: list[_Row], names: dict[int, _Name]) -> str | None:
    """The concept an unlabelled total of ``covered`` proves, if any.

    Drops the names of inferred totals it supersedes from ``names``.
    """
    totals = {row.concept for row in covered if row.concept in SECTION_TOTALS}
    section = _section_total(covered[0].section)
    if section is not None and totals <= {section}:
        for row in covered:
            if row.inferred is not None and row.concept == section:
                names.pop(row.inferred, None)  # a partial sum of the same section
        return section
    if all(row.concept is not None for row in covered):
        return COMBINED_TOTALS.get(frozenset(row.concept for row in covered if row.concept))
    return None


def _apply(candidate: NormalizedCandidate, name: _Name) -> None:
    candidate.concept = name.concept
    candidate.mapping_method = MAPPING_METHOD
    candidate.unit = CONCEPTS_BY_KEY[name.concept].unit
    # The page prints no label; say so instead of leaving the label empty.
    candidate.original_label = name.label
    candidate.issues = [i for i in candidate.issues if i.code != "unmapped_label"]
    candidate.issues.append(
        warning(
            "subtotal_inferred",
            f"printed without a label; read as {name.concept} because it equals "
            f"{name.reason}. Check the total on the page",
        )
    )
    candidate.transformation.append(
        TransformationStep(
            operation="identify_subtotal",
            description=f"unlabelled figure equals {name.reason}",
        )
    )


def identify_subtotals(table: StatementTable, candidates: list[NormalizedCandidate]) -> None:
    """Name unlabelled totals of a balance sheet, in place.

    ``candidates`` are the table's cells normalized in order. Labelled totals
    also replace their rows, so a total printed after them adds up correctly.
    """
    if table.statement_type is not StatementType.FINANCIAL_POSITION:
        return
    columns: dict[tuple[int, str], list[_Row]] = {}
    names: dict[int, _Name] = {}
    for position, (cell, candidate) in enumerate(zip(table.cells, candidates, strict=True)):
        value, scale = candidate.normalized_value, candidate.original_scale
        if value is None or scale is None or not cell.column_header:
            continue
        rows = columns.setdefault((cell.panel, cell.column_header), [])
        unlabelled = not cell.label.strip()
        labelled_total = (candidate.concept or "").startswith("total_")
        count = _components(rows, value, scale) if unlabelled or labelled_total else None
        if count is None:
            rows.append(_Row(value, scale, cell.section))
            continue
        covered = rows[-count:]
        del rows[-count:]
        concept = candidate.concept if labelled_total else _infer(covered, names)
        if unlabelled and concept is not None:
            names[position] = _name(concept, covered)
        rows.append(
            _Row(
                value,
                scale,
                covered[0].section,
                concept,
                position if unlabelled and concept is not None else None,
            )
        )
    for position, name in names.items():
        _apply(candidates[position], name)


def _name(concept: str, covered: list[_Row]) -> _Name:
    if concept in SECTION_TOTALS:
        section = covered[0].section
        return _Name(
            concept,
            f"[no label] total under '{section}'",
            f"the sum of the {len(covered)} rows above it under '{section}'",
        )
    parts = " + ".join(row.concept or "?" for row in covered)
    return _Name(concept, f"[no label] {concept.replace('_', ' ')}", f"{parts} above it")
