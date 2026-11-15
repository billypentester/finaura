"""Standard statement templates and the tables built from them.

Every company is shown with the same line items in the same order, so
statements can be read and compared side by side. A few lines belong to one
sector (royalty and exploration expenditure for exploration and production
companies): every company of that sector shows them, no other company does.
A line shows the company's
verified fact for the period; where there is none, a third-party figure
stands in, marked as such. A line with neither stays empty. Nothing is
derived or estimated here.
"""

import uuid
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.orm import Session

from finura.companies.models import Company
from finura.evidence.enums import EvidenceStatus
from finura.evidence.models import SourceDocument
from finura.financials.enums import FactUnit, PeriodType, StatementScope
from finura.financials.fiscal import Column, Frequency, column, in_frequency
from finura.financials.models import FinancialFact
from finura.normalization.taxonomy import CONCEPTS, PeriodNature
from finura.observations import service as observations
from finura.observations.service import FallbackValue


class StatementKind(StrEnum):
    INCOME_STATEMENT = "income_statement"
    BALANCE_SHEET = "balance_sheet"
    CASH_FLOW = "cash_flow"


class Emphasis(StrEnum):
    ITEM = "item"
    SUBTOTAL = "subtotal"
    TOTAL = "total"


@dataclass(frozen=True)
class Line:
    label: str
    concepts: tuple[str, ...]
    """The concepts that report this line, in order of preference."""
    emphasis: Emphasis = Emphasis.ITEM
    sectors: frozenset[str] = frozenset()
    """The sector codes the line is shown for; empty for every sector."""

    @property
    def key(self) -> str:
        return self.concepts[0]

    def applies_to(self, sector_code: str) -> bool:
        return not self.sectors or sector_code in self.sectors


@dataclass(frozen=True)
class Section:
    title: str | None
    lines: tuple[Line, ...]


@dataclass(frozen=True)
class Template:
    kind: StatementKind
    title: str
    sections: tuple[Section, ...]
    balances: bool
    """Columns are balance-sheet dates rather than periods."""
    cumulative: bool = False
    """Interim periods are reported year to date (see ``fiscal.in_frequency``)."""


def _line(
    label: str,
    *concepts: str,
    emphasis: Emphasis = Emphasis.ITEM,
    sectors: frozenset[str] = frozenset(),
) -> Line:
    return Line(label, concepts, emphasis, sectors)


_SUBTOTAL, _TOTAL = Emphasis.SUBTOTAL, Emphasis.TOTAL
# Exploration and production (OGDC, MARI, PPL).
_EP = frozenset({"OIL_GAS_EXPLORATION"})

TEMPLATES: dict[StatementKind, Template] = {
    StatementKind.INCOME_STATEMENT: Template(
        StatementKind.INCOME_STATEMENT,
        "Income statement",
        (
            Section(
                None,
                (
                    _line("Revenue", "revenue"),
                    _line("Royalty", "royalty", sectors=_EP),
                    _line("Operating expenses", "operating_expenses", sectors=_EP),
                    _line("Transportation charges", "transportation_charges", sectors=_EP),
                    _line("Cost of sales", "cost_of_sales"),
                    _line("Gross profit", "gross_profit", emphasis=_SUBTOTAL),
                    _line("Distribution costs", "distribution_costs"),
                    _line("Administrative expenses", "administrative_expenses"),
                    _line("Exploration expenditure", "exploration_expenditure", sectors=_EP),
                    _line("Other expenses", "other_expenses"),
                    _line("Other income", "other_income"),
                    _line("Finance and other income", "finance_and_other_income", sectors=_EP),
                    _line("Operating profit", "operating_profit", emphasis=_SUBTOTAL),
                    _line("Finance costs", "finance_costs"),
                    _line(
                        "Workers' profit participation fund",
                        "workers_profit_participation_fund",
                        sectors=_EP,
                    ),
                    _line("Share of profit of associates", "share_of_profit_of_associates"),
                    _line(
                        "Profit before levies and income tax",
                        "profit_before_levies_and_income_tax",
                        emphasis=_SUBTOTAL,
                    ),
                    _line("Levies", "levies"),
                    _line("Profit before tax", "profit_before_tax", emphasis=_SUBTOTAL),
                    _line("Taxation", "income_tax_expense"),
                    _line("Profit after tax", "profit_after_tax", emphasis=_TOTAL),
                ),
            ),
            Section(
                "Per share",
                (
                    _line("Earnings per share, basic", "eps_basic", "eps_basic_and_diluted"),
                    _line("Earnings per share, diluted", "eps_diluted", "eps_basic_and_diluted"),
                ),
            ),
        ),
        balances=False,
    ),
    StatementKind.BALANCE_SHEET: Template(
        StatementKind.BALANCE_SHEET,
        "Balance sheet",
        (
            Section(
                "Assets",
                (
                    _line("Property, plant and equipment", "property_plant_and_equipment"),
                    _line(
                        "Development and production assets",
                        "development_and_production_assets",
                        sectors=_EP,
                    ),
                    _line(
                        "Exploration and evaluation assets",
                        "exploration_and_evaluation_assets",
                        sectors=_EP,
                    ),
                    _line("Intangible assets", "intangible_assets"),
                    _line("Long-term investments", "long_term_investments"),
                    _line(
                        "Total non-current assets", "total_non_current_assets", emphasis=_SUBTOTAL
                    ),
                    _line("Stores, spares and loose tools", "stores_spares_and_loose_tools"),
                    _line("Stock in trade", "stock_in_trade"),
                    _line("Trade debts", "trade_debts"),
                    _line("Short-term investments", "short_term_investments"),
                    _line("Cash and bank balances", "cash_and_bank_balances"),
                    _line("Total current assets", "total_current_assets", emphasis=_SUBTOTAL),
                    _line("Total assets", "total_assets", emphasis=_TOTAL),
                ),
            ),
            Section(
                "Equity",
                (
                    _line("Share capital", "share_capital"),
                    _line("Reserves", "reserves"),
                    _line("Unappropriated profit", "unappropriated_profit"),
                    _line("Non-controlling interest", "non_controlling_interest"),
                    _line("Total equity", "total_equity", emphasis=_SUBTOTAL),
                ),
            ),
            Section(
                "Liabilities",
                (
                    _line("Long-term borrowings", "long_term_borrowings"),
                    _line("Lease liabilities", "lease_liabilities"),
                    _line("Deferred tax liability", "deferred_tax_liability"),
                    _line("Deferred employee benefits", "deferred_employee_benefits"),
                    _line(
                        "Provision for decommissioning cost",
                        "provision_for_decommissioning_cost",
                        sectors=_EP,
                    ),
                    _line(
                        "Total non-current liabilities",
                        "total_non_current_liabilities",
                        emphasis=_SUBTOTAL,
                    ),
                    _line("Trade and other payables", "trade_and_other_payables"),
                    _line("Short-term borrowings", "short_term_borrowings"),
                    _line(
                        "Current portion of long-term borrowings",
                        "current_portion_of_long_term_borrowings",
                    ),
                    _line(
                        "Current portion of lease liabilities",
                        "current_portion_of_lease_liabilities",
                    ),
                    _line(
                        "Total current liabilities", "total_current_liabilities", emphasis=_SUBTOTAL
                    ),
                    _line("Total liabilities", "total_liabilities", emphasis=_SUBTOTAL),
                    _line(
                        "Total equity and liabilities",
                        "total_equity_and_liabilities",
                        emphasis=_TOTAL,
                    ),
                ),
            ),
        ),
        balances=True,
    ),
    StatementKind.CASH_FLOW: Template(
        StatementKind.CASH_FLOW,
        "Cash flow",
        (
            Section(
                "Operating activities",
                (
                    _line("Cash generated from operations", "cash_generated_from_operations"),
                    _line("Finance costs paid", "finance_costs_paid"),
                    _line("Income taxes paid", "income_taxes_paid"),
                    _line(
                        "Net cash from operating activities",
                        "net_cash_from_operating_activities",
                        emphasis=_SUBTOTAL,
                    ),
                ),
            ),
            Section(
                "Investing activities",
                (
                    _line("Capital expenditure", "capital_expenditure"),
                    _line(
                        "Proceeds from disposal of fixed assets",
                        "proceeds_from_disposal_of_fixed_assets",
                    ),
                    _line("Interest received", "interest_received"),
                    _line("Dividends received", "dividends_received"),
                    _line(
                        "Net cash from investing activities",
                        "net_cash_from_investing_activities",
                        emphasis=_SUBTOTAL,
                    ),
                ),
            ),
            Section(
                "Financing activities",
                (
                    _line("Dividends paid", "dividends_paid"),
                    _line(
                        "Net cash from financing activities",
                        "net_cash_from_financing_activities",
                        emphasis=_SUBTOTAL,
                    ),
                ),
            ),
            Section(
                "Cash and cash equivalents",
                (
                    _line("Net change in cash", "net_change_in_cash", emphasis=_SUBTOTAL),
                    _line("At beginning of period", "cash_and_cash_equivalents_opening"),
                    _line("Effect of exchange rate changes", "effect_of_exchange_rate_changes"),
                    _line("At end of period", "cash_and_cash_equivalents_closing", emphasis=_TOTAL),
                ),
            ),
        ),
        balances=False,
        cumulative=True,
    ),
}

_NATURE = {concept.key: concept.nature for concept in CONCEPTS}

DEFAULT_PERIODS = {Frequency.ANNUAL: 5, Frequency.QUARTERLY: 8}


@dataclass(frozen=True)
class Cell:
    value: Decimal
    unit: FactUnit
    fact: FinancialFact | None = None
    third_party: FallbackValue | None = None


@dataclass(frozen=True)
class TableLine:
    line: Line
    cells: list[Cell | None]
    """One per column."""


@dataclass(frozen=True)
class TableSection:
    title: str | None
    lines: list[TableLine]


@dataclass(frozen=True)
class StatementTable:
    template: Template
    columns: list[Column]
    sections: list[TableSection]

    @property
    def facts(self) -> list[FinancialFact]:
        return [
            cell.fact
            for section in self.sections
            for line in section.lines
            for cell in line.cells
            if cell is not None and cell.fact is not None
        ]


_PeriodKey = tuple[str, PeriodType, date | None, date]


def _key(concept: str, column: Column) -> _PeriodKey:
    """Where a concept's value for a column is stored: opening and closing cash
    are balances at the dates around the column's period."""
    nature = _NATURE[concept]
    if nature is PeriodNature.OPENING_BALANCE and column.period_start is not None:
        return (concept, PeriodType.INSTANT, None, column.period_start - timedelta(days=1))
    if nature is PeriodNature.CLOSING_BALANCE:
        return (concept, PeriodType.INSTANT, None, column.period_end)
    return (concept, column.period_type, column.period_start, column.period_end)


def _latest_verified_facts(
    session: Session, company_id: uuid.UUID, scope: StatementScope, concepts: set[str]
) -> dict[_PeriodKey, FinancialFact]:
    """One verified fact per concept and period: from the most recent report,
    which carries any restatement."""
    rows = session.scalars(
        select(FinancialFact)
        .join(SourceDocument, SourceDocument.id == FinancialFact.source_document_id)
        .where(
            FinancialFact.company_id == company_id,
            FinancialFact.statement_scope == scope,
            FinancialFact.validation_status == EvidenceStatus.VERIFIED,
            FinancialFact.concept.in_(concepts),
        )
        .order_by(
            SourceDocument.reporting_period_end.desc().nulls_last(),
            SourceDocument.publication_date.desc().nulls_last(),
            FinancialFact.created_at.desc(),
        )
    )
    facts: dict[_PeriodKey, FinancialFact] = {}
    for fact in rows:
        facts.setdefault((fact.concept, fact.period_type, fact.period_start, fact.period_end), fact)
    return facts


def build_statement(
    session: Session,
    company: Company,
    kind: StatementKind,
    *,
    scope: StatementScope,
    frequency: Frequency,
    periods: int,
) -> StatementTable:
    """The company's statement in the standard template, latest ``periods`` columns first."""
    template = TEMPLATES[kind]
    sections = [
        (section.title, [line for line in section.lines if line.applies_to(company.sector_code)])
        for section in template.sections
    ]
    lines = [line for _, section_lines in sections for line in section_lines]
    concepts = {c for line in lines for c in line.concepts}
    facts = _latest_verified_facts(session, company.id, scope, concepts)
    third_party = {
        key: values
        for key, values in observations.fallback_values(session, company.id, scope).items()
        if key[0] in concepts
    }

    # Columns are the periods (or dates) that carry any of the template's own lines.
    year_end = company.fiscal_year_end_month
    found = {
        (period_type, start, end)
        for concept, period_type, start, end in (*facts, *third_party)
        if _NATURE[concept] in (PeriodNature.DURATION, PeriodNature.INSTANT)
        and (period_type is PeriodType.INSTANT) == template.balances
        and in_frequency(period_type, end, frequency, year_end, cumulative=template.cumulative)
    }
    columns = [
        column(period_type, start, end, year_end)
        for period_type, start, end in sorted(
            found, key=lambda p: (p[2], p[0] is PeriodType.QUARTER), reverse=True
        )[:periods]
    ]

    def cell(line: Line, period: Column) -> Cell | None:
        for concept in line.concepts:
            fact = facts.get(_key(concept, period))
            if fact is not None:
                return Cell(fact.normalized_value, fact.unit, fact=fact)
        for concept in line.concepts:
            values = third_party.get(_key(concept, period))
            if values:
                best = values[0]
                return Cell(best.observation.value, best.observation.unit, third_party=best)
        return None

    return StatementTable(
        template,
        columns,
        [
            TableSection(
                title,
                [
                    TableLine(line, [cell(line, period) for period in columns])
                    for line in section_lines
                ],
            )
            for title, section_lines in sections
        ],
    )
