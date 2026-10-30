"""Naming section totals printed without a label.

Balance sheets often print a section's total as a bare figure under a rule
line. Such a figure is named only when arithmetic proves what it is: it must
equal the sum of the rows directly above it in the same panel and column
(nested totals first replace the rows they add up), and the heading those
rows sit under must name a section total the taxonomy knows, such as
"NON - CURRENT LIABILITIES". Nothing is inferred from position or size alone,
and every inferred mapping is a warning the reviewer must acknowledge.
"""

from dataclasses import dataclass
from decimal import Decimal

from finura.extraction.types import StatementTable
from finura.financials.enums import StatementType
from finura.financials.schemas import TransformationStep
from finura.normalization.normalizer import NormalizedCandidate
from finura.normalization.taxonomy import lookup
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
MIN_COMPONENTS = 2


@dataclass(frozen=True)
class _Row:
    value: Decimal
    scale: Decimal
    section: str | None
    """Heading of the first printed row this item covers."""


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


def _name(candidate: NormalizedCandidate, section: str, count: int) -> None:
    concept = lookup(StatementType.FINANCIAL_POSITION, f"total {section}")
    if concept is None or concept.key not in SECTION_TOTALS:
        return
    candidate.concept = concept.key
    candidate.mapping_method = MAPPING_METHOD
    candidate.unit = concept.unit
    # The page prints no label; say so instead of leaving the label empty.
    candidate.original_label = f"[no label] total under '{section}'"
    candidate.issues = [i for i in candidate.issues if i.code != "unmapped_label"]
    candidate.issues.append(
        warning(
            "subtotal_inferred",
            f"printed without a label; read as {concept.key} because it equals the sum of "
            f"the {count} rows above it under '{section}'. Check the total on the page",
        )
    )
    candidate.transformation.append(
        TransformationStep(
            operation="identify_subtotal",
            description=f"unlabelled figure equals the sum of the {count} rows above it "
            f"under the heading '{section}'",
        )
    )


def identify_subtotals(table: StatementTable, candidates: list[NormalizedCandidate]) -> None:
    """Name unlabelled section totals of a balance sheet, in place.

    ``candidates`` are the table's cells normalized in order. Labelled totals
    also replace their rows, so a total printed after them adds up correctly.
    """
    if table.statement_type is not StatementType.FINANCIAL_POSITION:
        return
    columns: dict[tuple[int, str], list[_Row]] = {}
    for cell, candidate in zip(table.cells, candidates, strict=True):
        value, scale = candidate.normalized_value, candidate.original_scale
        if value is None or scale is None or not cell.column_header:
            continue
        rows = columns.setdefault((cell.panel, cell.column_header), [])
        unlabelled = not cell.label.strip()
        is_total = unlabelled or (candidate.concept or "").startswith("total_")
        count = _components(rows, value, scale) if is_total else None
        if count is None:
            rows.append(_Row(value, scale, cell.section))
            continue
        first = rows[-count]
        del rows[-count:]
        rows.append(_Row(value, scale, first.section))
        if unlabelled and first.section:
            _name(candidate, first.section, count)
