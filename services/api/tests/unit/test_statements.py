"""Fiscal period names and the standard statement templates."""

from datetime import date

import pytest

from finura.companies.reference_data import SECTORS
from finura.financials.enums import PeriodType, StatementType
from finura.financials.fiscal import Frequency, fiscal_label, in_frequency
from finura.financials.statements import TEMPLATES, StatementKind
from finura.normalization.taxonomy import CONCEPTS

_ANNUAL, _QUARTER, _YTD, _INSTANT = (
    PeriodType.ANNUAL,
    PeriodType.QUARTER,
    PeriodType.YEAR_TO_DATE,
    PeriodType.INSTANT,
)


@pytest.mark.parametrize(
    ("period_type", "start", "end", "year_end", "expected"),
    [
        (_ANNUAL, date(2025, 1, 1), date(2025, 12, 31), 12, "FY2025"),
        (_QUARTER, date(2025, 7, 1), date(2025, 9, 30), 12, "FY2025 Q3"),
        (_YTD, date(2025, 1, 1), date(2025, 9, 30), 12, "FY2025 9M"),
        # June year end: September 2025 closes Q1 of FY2026.
        (_QUARTER, date(2025, 7, 1), date(2025, 9, 30), 6, "FY2026 Q1"),
        (_YTD, date(2025, 7, 1), date(2025, 12, 31), 6, "FY2026 6M"),
        (_INSTANT, None, date(2026, 6, 30), 6, "FY2026"),
        (_INSTANT, None, date(2026, 3, 31), 6, "FY2026 Q3"),
        (_ANNUAL, date(2025, 7, 1), date(2026, 6, 30), 6, "FY2026"),
        (_INSTANT, None, date(2026, 4, 30), 6, "2026-04-30"),  # not a quarter end
    ],
)
def test_fiscal_labels(
    period_type: PeriodType, start: date | None, end: date, year_end: int, expected: str
) -> None:
    assert fiscal_label(period_type, start, end, year_end) == expected


@pytest.mark.parametrize(
    ("period_type", "end", "frequency", "cumulative", "expected"),
    [
        (_ANNUAL, date(2025, 12, 31), Frequency.ANNUAL, False, True),
        (_QUARTER, date(2025, 9, 30), Frequency.ANNUAL, False, False),
        (_QUARTER, date(2025, 9, 30), Frequency.QUARTERLY, False, True),
        (_YTD, date(2025, 9, 30), Frequency.QUARTERLY, False, False),
        (_ANNUAL, date(2025, 12, 31), Frequency.QUARTERLY, False, False),
        # Cash flows are reported year to date: the quarterly view shows every interim period.
        (_YTD, date(2025, 9, 30), Frequency.QUARTERLY, True, True),
        (_ANNUAL, date(2025, 12, 31), Frequency.QUARTERLY, True, True),
        (_INSTANT, date(2025, 12, 31), Frequency.ANNUAL, False, True),
        (_INSTANT, date(2025, 9, 30), Frequency.ANNUAL, False, False),
        (_INSTANT, date(2025, 9, 30), Frequency.QUARTERLY, False, True),
        (_INSTANT, date(2025, 8, 31), Frequency.QUARTERLY, False, False),
    ],
)
def test_frequency_filter(
    period_type: PeriodType, end: date, frequency: Frequency, cumulative: bool, expected: bool
) -> None:
    assert in_frequency(period_type, end, frequency, 12, cumulative=cumulative) is expected


_STATEMENT_TYPES = {
    StatementKind.INCOME_STATEMENT: StatementType.PROFIT_OR_LOSS,
    StatementKind.BALANCE_SHEET: StatementType.FINANCIAL_POSITION,
    StatementKind.CASH_FLOW: StatementType.CASH_FLOWS,
}


@pytest.mark.parametrize("kind", list(StatementKind))
def test_templates_use_known_concepts_of_their_statement_once(kind: StatementKind) -> None:
    concepts = {c.key: c for c in CONCEPTS}
    lines = [line for section in TEMPLATES[kind].sections for line in section.lines]
    keys = [line.key for line in lines]
    assert len(keys) == len(set(keys))
    for line in lines:
        for concept in line.concepts:
            assert _STATEMENT_TYPES[kind] in concepts[concept].statement_types, concept


def test_sector_lines_name_registered_sectors() -> None:
    registered = {sector.code for sector in SECTORS}
    for template in TEMPLATES.values():
        for section in template.sections:
            for line in section.lines:
                assert line.sectors <= registered, line.key


def test_exploration_lines_show_for_exploration_companies_only() -> None:
    lines = [
        line
        for section in TEMPLATES[StatementKind.INCOME_STATEMENT].sections
        for line in section.lines
    ]
    royalty = next(line for line in lines if line.key == "royalty")
    revenue = next(line for line in lines if line.key == "revenue")
    assert royalty.applies_to("OIL_GAS_EXPLORATION")
    assert not royalty.applies_to("FERTILIZER")
    assert revenue.applies_to("FERTILIZER")
    assert revenue.applies_to("OIL_GAS_EXPLORATION")
