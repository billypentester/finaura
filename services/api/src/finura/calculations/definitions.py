"""Metric definitions: every formula Finura calculates, as inspectable data.

A metric is ``numerator / denominator`` (or just a numerator, for amounts),
where each side is a signed sum of financial concepts. Signs follow the
statements: costs, taxes and capital expenditure are stored negative as
printed, so "tax expense" enters a formula as ``-income_tax_expense``.

Bases:
- ``instant``: all inputs at the same balance-sheet date;
- ``duration``: all inputs for the same period (same type, start and end);
- ``average_balance``: a duration numerator over the average of a balance at
  the day before the period starts and at its end. The result is for that
  period and is never annualized.

Growth metrics compare one concept with the same concept in a comparable
period (see ``engine``).
"""

from dataclasses import dataclass
from enum import StrEnum

CALCULATION_VERSION = "calc-0.2.0"
"""Bump whenever a formula or rule changes, so stored results stay attributable."""

# Sectors whose statements make these industrial metrics meaningless
# (banks report interest income instead of revenue and cost of sales, etc.).
FINANCIAL_SECTORS = frozenset(
    {"COMMERCIAL BANKS", "INSURANCE", "MODARABAS", "INV. BANKS / INV. COS. / SECURITIES COS."}
)


class Basis(StrEnum):
    INSTANT = "instant"
    DURATION = "duration"
    AVERAGE_BALANCE = "average_balance"


class MetricUnit(StrEnum):
    RATIO = "ratio"
    """A fraction: 0.25 means 25%."""
    TIMES = "times"
    """A multiple: 4.0 means four times."""
    MONETARY = "monetary"


class Category(StrEnum):
    PROFITABILITY = "profitability"
    BALANCE_SHEET = "balance_sheet"
    CASH_FLOW = "cash_flow"
    GROWTH = "growth"


Term = tuple[int, str]
"""(sign, concept): +1 or -1 times the concept's value."""


@dataclass(frozen=True)
class MetricDefinition:
    key: str
    name: str
    category: Category
    unit: MetricUnit
    basis: Basis
    formula: str
    """Human-readable formula, recorded with every result."""
    numerator: tuple[Term, ...]
    denominator: tuple[Term, ...] = ()
    """Empty for amounts."""
    positive_denominator: bool = True
    """Refuse a zero or negative denominator (e.g. a margin on negative revenue)."""
    excluded_sectors: frozenset[str] = FINANCIAL_SECTORS
    note: str | None = None

    @property
    def concepts(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(c for _, c in (*self.numerator, *self.denominator)))


@dataclass(frozen=True)
class GrowthDefinition:
    key: str
    name: str
    concept: str
    comparison: str
    """``prior_year``: same period a year earlier; ``prior_quarter``: the quarter
    immediately before; ``fiscal_year_end``: the last fiscal year-end balance."""
    excluded_sectors: frozenset[str] = FINANCIAL_SECTORS
    category: Category = Category.GROWTH
    unit: MetricUnit = MetricUnit.RATIO

    @property
    def formula(self) -> str:
        return f"{self.concept} / {self.concept} ({self.comparison.replace('_', ' ')}) - 1"


_BORROWINGS: tuple[Term, ...] = (
    (1, "long_term_borrowings"),
    (1, "current_portion_of_long_term_borrowings"),
    (1, "short_term_borrowings"),
)

METRICS: tuple[MetricDefinition, ...] = (
    # Profitability (same period)
    MetricDefinition(
        "gross_margin",
        "Gross margin",
        Category.PROFITABILITY,
        MetricUnit.RATIO,
        Basis.DURATION,
        "gross_profit / revenue",
        ((1, "gross_profit"),),
        ((1, "revenue"),),
    ),
    MetricDefinition(
        "operating_margin",
        "Operating margin",
        Category.PROFITABILITY,
        MetricUnit.RATIO,
        Basis.DURATION,
        "operating_profit / revenue",
        ((1, "operating_profit"),),
        ((1, "revenue"),),
    ),
    MetricDefinition(
        "pretax_margin",
        "Pre-tax margin",
        Category.PROFITABILITY,
        MetricUnit.RATIO,
        Basis.DURATION,
        "profit_before_tax / revenue",
        ((1, "profit_before_tax"),),
        ((1, "revenue"),),
    ),
    MetricDefinition(
        "net_margin",
        "Net margin",
        Category.PROFITABILITY,
        MetricUnit.RATIO,
        Basis.DURATION,
        "profit_after_tax / revenue",
        ((1, "profit_after_tax"),),
        ((1, "revenue"),),
    ),
    MetricDefinition(
        "effective_tax_rate",
        "Effective tax rate",
        Category.PROFITABILITY,
        MetricUnit.RATIO,
        Basis.DURATION,
        "-income_tax_expense / profit_before_tax",
        ((-1, "income_tax_expense"),),
        ((1, "profit_before_tax"),),
        note="Not meaningful when profit before tax is zero or negative.",
    ),
    MetricDefinition(
        "interest_coverage",
        "Interest coverage",
        Category.PROFITABILITY,
        MetricUnit.TIMES,
        Basis.DURATION,
        "(profit_before_tax - finance_costs) / -finance_costs",
        ((1, "profit_before_tax"), (-1, "finance_costs")),
        ((-1, "finance_costs"),),
        note="Earnings before finance cost and tax over finance cost. "
        "Finance costs are stored negative.",
    ),
    MetricDefinition(
        "return_on_assets",
        "Return on average assets (period, not annualized)",
        Category.PROFITABILITY,
        MetricUnit.RATIO,
        Basis.AVERAGE_BALANCE,
        "profit_after_tax / average(total_assets at period start, total_assets at period end)",
        ((1, "profit_after_tax"),),
        ((1, "total_assets"),),
    ),
    MetricDefinition(
        "return_on_equity",
        "Return on average equity (period, not annualized)",
        Category.PROFITABILITY,
        MetricUnit.RATIO,
        Basis.AVERAGE_BALANCE,
        "profit_after_tax / average(total_equity at period start, total_equity at period end)",
        ((1, "profit_after_tax"),),
        ((1, "total_equity"),),
        note="Uses total equity including any non-controlling interest.",
    ),
    # Balance sheet (same date)
    MetricDefinition(
        "gross_borrowings",
        "Gross borrowings",
        Category.BALANCE_SHEET,
        MetricUnit.MONETARY,
        Basis.INSTANT,
        "long_term_borrowings + current_portion_of_long_term_borrowings + short_term_borrowings",
        _BORROWINGS,
        note="Excludes lease liabilities.",
    ),
    MetricDefinition(
        "net_debt",
        "Net debt (negative = net cash)",
        Category.BALANCE_SHEET,
        MetricUnit.MONETARY,
        Basis.INSTANT,
        "gross borrowings - cash_and_bank_balances",
        (*_BORROWINGS, (-1, "cash_and_bank_balances")),
    ),
    MetricDefinition(
        "net_debt_after_short_term_investments",
        "Net debt after short-term investments (negative = net cash)",
        Category.BALANCE_SHEET,
        MetricUnit.MONETARY,
        Basis.INSTANT,
        "gross borrowings - cash_and_bank_balances - short_term_investments",
        (*_BORROWINGS, (-1, "cash_and_bank_balances"), (-1, "short_term_investments")),
        note="Treats all short-term investments as cash-like; check what they hold.",
    ),
    MetricDefinition(
        "borrowings_to_total_assets",
        "Borrowings to total assets",
        Category.BALANCE_SHEET,
        MetricUnit.RATIO,
        Basis.INSTANT,
        "gross borrowings / total_assets",
        _BORROWINGS,
        ((1, "total_assets"),),
    ),
    MetricDefinition(
        "debt_to_equity",
        "Debt to equity",
        Category.BALANCE_SHEET,
        MetricUnit.TIMES,
        Basis.INSTANT,
        "gross borrowings / total_equity",
        _BORROWINGS,
        ((1, "total_equity"),),
        note="Not meaningful when equity is zero or negative.",
    ),
    MetricDefinition(
        "equity_ratio",
        "Equity to total assets",
        Category.BALANCE_SHEET,
        MetricUnit.RATIO,
        Basis.INSTANT,
        "total_equity / total_assets",
        ((1, "total_equity"),),
        ((1, "total_assets"),),
    ),
    MetricDefinition(
        "current_ratio",
        "Current ratio",
        Category.BALANCE_SHEET,
        MetricUnit.TIMES,
        Basis.INSTANT,
        "total_current_assets / total_current_liabilities",
        ((1, "total_current_assets"),),
        ((1, "total_current_liabilities"),),
    ),
    # Cash flow (same period)
    MetricDefinition(
        "free_cash_flow",
        "Free cash flow",
        Category.CASH_FLOW,
        MetricUnit.MONETARY,
        Basis.DURATION,
        "net_cash_from_operating_activities + capital_expenditure",
        ((1, "net_cash_from_operating_activities"), (1, "capital_expenditure")),
        note="Capital expenditure is stored negative, so it is added.",
    ),
    MetricDefinition(
        "cash_conversion",
        "Operating cash flow to profit",
        Category.CASH_FLOW,
        MetricUnit.TIMES,
        Basis.DURATION,
        "net_cash_from_operating_activities / profit_after_tax",
        ((1, "net_cash_from_operating_activities"),),
        ((1, "profit_after_tax"),),
        note="Not meaningful when profit is zero or negative.",
    ),
    MetricDefinition(
        "capex_to_revenue",
        "Capital expenditure to revenue",
        Category.CASH_FLOW,
        MetricUnit.RATIO,
        Basis.DURATION,
        "-capital_expenditure / revenue",
        ((-1, "capital_expenditure"),),
        ((1, "revenue"),),
    ),
)

GROWTH: tuple[GrowthDefinition, ...] = tuple(
    GrowthDefinition(
        f"{concept}_growth_{suffix}", f"{label} growth ({description})", concept, comparison
    )
    for concept, label in (
        ("revenue", "Revenue"),
        ("gross_profit", "Gross profit"),
        ("profit_after_tax", "Profit after tax"),
        ("eps_basic_and_diluted", "EPS"),
        ("net_cash_from_operating_activities", "Operating cash flow"),
    )
    for comparison, suffix, description in (
        ("prior_year", "yoy", "vs same period last year"),
        ("prior_quarter", "qoq", "vs preceding quarter"),
    )
) + tuple(
    GrowthDefinition(
        f"{concept}_change_since_year_end",
        f"{label} change since fiscal year end",
        concept,
        "fiscal_year_end",
    )
    for concept, label in (
        ("total_assets", "Total assets"),
        ("cash_and_bank_balances", "Cash and bank balances"),
    )
)

DERIVED_CONCEPTS: dict[str, tuple[Term, ...]] = {
    # Used only when no verified fact exists for the concept itself.
    "total_equity": ((1, "total_equity_and_liabilities"), (-1, "total_liabilities")),
}


def all_keys() -> list[str]:
    return [m.key for m in METRICS] + [g.key for g in GROWTH]
