"""Financial concepts and the printed labels that map to them.

Mapping is exact-match on a normalized label within one statement type. A
label that is not listed stays unmapped and is flagged for review; Finura
never maps by similarity.

Values are stored with the sign they are printed with; Finura never flips a
sign. Labels whose wording states a direction ("Net cash used in investing
activities", "Net decrease in cash") and concepts that are always payments
("Dividend paid") are mapped only together with a sign check: the value must
be printed negative, otherwise normalization raises ``sign_ambiguous``.
"""

import re
from dataclasses import dataclass
from enum import StrEnum

from finura.financials.enums import FactUnit, StatementType

# Only asides that cannot change what a line measures are dropped. Any other
# parenthetical ("Turnover (gross of sales tax)") stays part of the label, so
# the line does not match a concept it does not mean.
_HARMLESS_ASIDE = re.compile(
    r"\(\s*(?:rupees|rs\.?|pkr|restated|re-stated|unaudited|un-audited|audited)\s*\)"
)
# "x / (y)" and "(y) / x": the parenthesised alternative only says the value may be negative.
_SIGN_ALTERNATIVE = re.compile(
    r"\s*/\s*\((?:used in|decrease|increase|loss|profit)\)|"
    r"\((?:used in|decrease|increase|loss|profit)\)\s*/\s*"
)
_NON_ALPHANUMERIC = re.compile(r"[^a-z0-9]+")


class PeriodNature(StrEnum):
    DURATION = "duration"
    """Flow over the column's period (revenue, cash generated)."""
    INSTANT = "instant"
    """Balance at the column's date (total assets)."""
    CLOSING_BALANCE = "closing_balance"
    """Balance at the end of a duration column (cash at end of period)."""
    OPENING_BALANCE = "opening_balance"
    """Balance at the start of a duration column (cash at beginning of period)."""


@dataclass(frozen=True)
class Concept:
    key: str
    statement_types: frozenset[StatementType]
    unit: FactUnit
    nature: PeriodNature
    labels: tuple[str, ...]
    negative_labels: tuple[str, ...] = ()
    """Labels whose wording says the amount is negative ("Net cash used in ...").
    Accepted only when the value is printed negative as well."""
    outflow: bool = False
    """Always a payment (dividends paid, capital expenditure): must be printed negative."""
    inflow: bool = False
    """Never negative (revenue): a value printed negative belongs to another line."""


def normalize_label(label: str) -> str:
    """Lowercase, drop harmless asides and sign alternatives, strip punctuation."""
    text = label.lower().replace("&", " and ")
    text = _HARMLESS_ASIDE.sub(" ", text)
    text = _SIGN_ALTERNATIVE.sub(" ", text)
    return " ".join(_NON_ALPHANUMERIC.sub(" ", text).split())


_PL = frozenset({StatementType.PROFIT_OR_LOSS})
_PL_OCI = frozenset({StatementType.PROFIT_OR_LOSS, StatementType.COMPREHENSIVE_INCOME})
_OCI = frozenset({StatementType.COMPREHENSIVE_INCOME})
_FP = frozenset({StatementType.FINANCIAL_POSITION})
_CF = frozenset({StatementType.CASH_FLOWS})
_MONEY = FactUnit.MONETARY
_PER_SHARE = FactUnit.MONETARY_PER_SHARE
_FLOW = PeriodNature.DURATION
_BALANCE = PeriodNature.INSTANT

CONCEPTS: tuple[Concept, ...] = (
    # Profit or loss
    Concept(
        "revenue",
        _PL,
        _MONEY,
        _FLOW,
        (
            "revenue",
            "revenue - net",
            "revenue from contracts with customers",
            "sales",
            "sales - net",
            "net sales",
            "turnover",
            "turnover - net",
            "net turnover",
        ),
        inflow=True,
    ),
    Concept("cost_of_sales", _PL, _MONEY, _FLOW, ("cost of sales", "cost of goods sold")),
    Concept(
        "share_of_profit_of_associates",
        _PL,
        _MONEY,
        _FLOW,
        (
            "share of profit of associates",
            "share of profit of associates and joint venture",
            "share of profit of associates and joint ventures",
            "share of profit in associates - net of taxation",
        ),
    ),
    Concept("gross_profit", _PL, _MONEY, _FLOW, ("gross profit",)),
    Concept(
        "distribution_costs",
        _PL,
        _MONEY,
        _FLOW,
        (
            "distribution cost",
            "distribution costs",
            "selling and distribution expenses",
            "distribution and selling expenses",
        ),
    ),
    Concept(
        "administrative_expenses",
        _PL,
        _MONEY,
        _FLOW,
        (
            "administrative expenses",
            "general and administrative expenses",
            "general and administration expenses",
        ),
    ),
    Concept("other_income", _PL, _MONEY, _FLOW, ("other income",)),
    Concept("finance_and_other_income", _PL, _MONEY, _FLOW, ("finance and other income",)),
    # Exploration and production companies (OGDC, MARI, PPL).
    Concept("royalty", _PL, _MONEY, _FLOW, ("royalty",)),
    Concept("operating_expenses", _PL, _MONEY, _FLOW, ("operating expenses",)),
    Concept("transportation_charges", _PL, _MONEY, _FLOW, ("transportation charges",)),
    Concept(
        "exploration_expenditure",
        _PL,
        _MONEY,
        _FLOW,
        ("exploration and prospecting expenditure",),
    ),
    Concept(
        "workers_profit_participation_fund",
        _PL,
        _MONEY,
        _FLOW,
        ("workers' profit participation fund",),
    ),
    Concept("other_expenses", _PL, _MONEY, _FLOW, ("other expenses", "other operating expenses")),
    Concept(
        "finance_costs",
        _PL,
        _MONEY,
        _FLOW,
        ("finance cost", "finance costs", "financial charges", "finance charges"),
    ),
    Concept("operating_profit", _PL, _MONEY, _FLOW, ("operating profit", "profit from operations")),
    Concept(
        "profit_before_tax",
        _PL,
        _MONEY,
        _FLOW,
        ("profit before taxation", "profit before tax", "profit before income tax"),
    ),
    Concept(
        "profit_before_levies_and_income_tax",
        _PL,
        _MONEY,
        _FLOW,
        (
            "profit before income tax and final tax",
            "profit before income tax and final taxes",
            "profit before levies and income tax",
            "profit before levy and income tax",
        ),
    ),
    Concept(
        "levies",
        _PL,
        _MONEY,
        _FLOW,
        ("levies", "levy", "final taxes - levies", "final tax - levies"),
    ),
    Concept(
        "income_tax_expense",
        _PL,
        _MONEY,
        _FLOW,
        ("taxation", "income tax", "income tax expense", "provision for taxation"),
    ),
    Concept(
        "profit_after_tax",
        _PL_OCI,
        _MONEY,
        _FLOW,
        (
            "profit after taxation",
            "profit after tax",
            "profit for the period",
            "profit for the quarter",
            "profit for the year",
            "net profit for the period",
            "net profit for the year",
        ),
    ),
    Concept(
        "eps_basic_and_diluted",
        _PL,
        _PER_SHARE,
        _FLOW,
        ("earnings per share - basic and diluted", "basic and diluted earnings per share"),
    ),
    Concept(
        "eps_basic",
        _PL,
        _PER_SHARE,
        _FLOW,
        ("earnings per share - basic", "basic earnings per share"),
    ),
    Concept(
        "eps_diluted",
        _PL,
        _PER_SHARE,
        _FLOW,
        ("earnings per share - diluted", "diluted earnings per share"),
    ),
    # Comprehensive income
    Concept(
        "total_comprehensive_income",
        _OCI,
        _MONEY,
        _FLOW,
        (
            "total comprehensive income",
            "total comprehensive income for the period",
            "total comprehensive income for the quarter",
            "total comprehensive income for the year",
        ),
    ),
    # Financial position
    Concept("total_assets", _FP, _MONEY, _BALANCE, ("total assets",)),
    Concept("total_liabilities", _FP, _MONEY, _BALANCE, ("total liabilities",)),
    Concept(
        "total_equity",
        _FP,
        _MONEY,
        _BALANCE,
        ("total equity", "total equity and reserves", "total share capital and reserves"),
    ),
    Concept(
        "total_equity_and_liabilities", _FP, _MONEY, _BALANCE, ("total equity and liabilities",)
    ),
    Concept("total_current_assets", _FP, _MONEY, _BALANCE, ("total current assets",)),
    Concept("total_non_current_assets", _FP, _MONEY, _BALANCE, ("total non-current assets",)),
    Concept("total_current_liabilities", _FP, _MONEY, _BALANCE, ("total current liabilities",)),
    Concept(
        "total_non_current_liabilities", _FP, _MONEY, _BALANCE, ("total non-current liabilities",)
    ),
    Concept(
        "share_capital",
        _FP,
        _MONEY,
        _BALANCE,
        (
            "share capital",
            "issued, subscribed and paid up capital",
            "issued, subscribed and paid-up capital",
        ),
    ),
    Concept("reserves", _FP, _MONEY, _BALANCE, ("reserves",)),
    Concept(
        "property_plant_and_equipment", _FP, _MONEY, _BALANCE, ("property, plant and equipment",)
    ),
    Concept(
        "development_and_production_assets",
        _FP,
        _MONEY,
        _BALANCE,
        ("development and production assets",),
    ),
    Concept(
        "exploration_and_evaluation_assets",
        _FP,
        _MONEY,
        _BALANCE,
        ("exploration and evaluation assets",),
    ),
    Concept("deferred_employee_benefits", _FP, _MONEY, _BALANCE, ("deferred employee benefits",)),
    Concept(
        "provision_for_decommissioning_cost",
        _FP,
        _MONEY,
        _BALANCE,
        ("provision for decommissioning cost",),
    ),
    Concept("stock_in_trade", _FP, _MONEY, _BALANCE, ("stock in trade", "stock-in-trade")),
    Concept("trade_debts", _FP, _MONEY, _BALANCE, ("trade debts", "trade receivables")),
    Concept("cash_and_bank_balances", _FP, _MONEY, _BALANCE, ("cash and bank balances",)),
    Concept("trade_and_other_payables", _FP, _MONEY, _BALANCE, ("trade and other payables",)),
    Concept(
        "short_term_borrowings",
        _FP,
        _MONEY,
        _BALANCE,
        ("short term borrowings", "short-term borrowings", "short term borrowings - secured"),
    ),
    Concept(
        "long_term_borrowings",
        _FP,
        _MONEY,
        _BALANCE,
        ("long term borrowings", "long-term borrowings", "long term borrowings - secured"),
    ),
    Concept(
        "current_portion_of_long_term_borrowings",
        _FP,
        _MONEY,
        _BALANCE,
        (
            "current portion of long term borrowings",
            "current portion of long term borrowings - secured",
        ),
    ),
    Concept("lease_liabilities", _FP, _MONEY, _BALANCE, ("lease liabilities",)),
    Concept(
        "current_portion_of_lease_liabilities",
        _FP,
        _MONEY,
        _BALANCE,
        ("current portion of lease liabilities",),
    ),
    Concept(
        "deferred_tax_liability",
        _FP,
        _MONEY,
        _BALANCE,
        ("deferred tax liability", "deferred taxation"),
    ),
    Concept("long_term_investments", _FP, _MONEY, _BALANCE, ("long term investments",)),
    Concept("short_term_investments", _FP, _MONEY, _BALANCE, ("short term investments",)),
    Concept("intangible_assets", _FP, _MONEY, _BALANCE, ("intangible assets",)),
    Concept(
        "stores_spares_and_loose_tools",
        _FP,
        _MONEY,
        _BALANCE,
        ("stores, spares and loose tools", "stores, spare parts and loose tools"),
    ),
    Concept("unappropriated_profit", _FP, _MONEY, _BALANCE, ("unappropriated profit",)),
    Concept(
        "non_controlling_interest",
        _FP,
        _MONEY,
        _BALANCE,
        ("non-controlling interest", "non-controlling interests"),
    ),
    # Cash flows
    Concept(
        "net_cash_from_operating_activities",
        _CF,
        _MONEY,
        _FLOW,
        (
            "net cash generated from operating activities",
            "net cash generated from / (used in) operating activities",
            "net cash (used in) / generated from operating activities",
            "net cash from operating activities",
        ),
        negative_labels=("net cash used in operating activities",),
    ),
    Concept(
        "net_cash_from_investing_activities",
        _CF,
        _MONEY,
        _FLOW,
        (
            "net cash generated from / (used in) investing activities",
            "net cash (used in) / generated from investing activities",
            "net cash from investing activities",
        ),
        negative_labels=("net cash used in investing activities",),
    ),
    Concept(
        "net_cash_from_financing_activities",
        _CF,
        _MONEY,
        _FLOW,
        (
            "net cash generated from / (used in) financing activities",
            "net cash (used in) / generated from financing activities",
            "net cash from financing activities",
        ),
        negative_labels=("net cash used in financing activities",),
    ),
    Concept(
        "net_change_in_cash",
        _CF,
        _MONEY,
        _FLOW,
        (
            "net increase / (decrease) in cash and cash equivalents",
            "net (decrease) / increase in cash and cash equivalents",
        ),
        negative_labels=("net decrease in cash and cash equivalents",),
    ),
    Concept(
        "effect_of_exchange_rate_changes",
        _CF,
        _MONEY,
        _FLOW,
        (
            "effect of exchange rate changes",
            "effect of exchange rate changes on cash and cash equivalents",
            "effect of movements in exchange rate on cash and cash equivalents",
        ),
    ),
    Concept(
        "cash_generated_from_operations",
        _CF,
        _MONEY,
        _FLOW,
        ("cash generated from operations", "cash generated from / (used in) operations"),
    ),
    Concept(
        "finance_costs_paid",
        _CF,
        _MONEY,
        _FLOW,
        ("finance cost paid", "finance costs paid"),
        outflow=True,
    ),
    Concept(
        "income_taxes_paid",
        _CF,
        _MONEY,
        _FLOW,
        ("income taxes paid", "income tax paid", "taxes paid", "income taxes and levies paid"),
        outflow=True,
    ),
    Concept(
        "capital_expenditure",
        _CF,
        _MONEY,
        _FLOW,
        (
            "fixed capital expenditure",
            "capital expenditure",
            "purchase of property, plant and equipment",
        ),
        outflow=True,
    ),
    Concept(
        "proceeds_from_disposal_of_fixed_assets",
        _CF,
        _MONEY,
        _FLOW,
        (
            "proceeds from sale of operating fixed assets",
            "proceeds from sale of property, plant and equipment",
            "proceeds from disposal of property, plant and equipment",
        ),
    ),
    Concept(
        "interest_received",
        _CF,
        _MONEY,
        _FLOW,
        ("interest received", "interest and profit received", "profit received"),
    ),
    Concept("dividends_received", _CF, _MONEY, _FLOW, ("dividend received", "dividends received")),
    Concept(
        "dividends_paid", _CF, _MONEY, _FLOW, ("dividend paid", "dividends paid"), outflow=True
    ),
    Concept(
        "cash_and_cash_equivalents_opening",
        _CF,
        _MONEY,
        PeriodNature.OPENING_BALANCE,
        (
            "cash and cash equivalents at beginning of the period",
            "cash and cash equivalents at beginning of the quarter",
            "cash and cash equivalents at the beginning of the period",
            "cash and cash equivalents at beginning of the year",
            "cash and cash equivalents at the beginning of the year",
        ),
    ),
    Concept(
        "cash_and_cash_equivalents_closing",
        _CF,
        _MONEY,
        PeriodNature.CLOSING_BALANCE,
        (
            "cash and cash equivalents at end of the period",
            "cash and cash equivalents at end of the quarter",
            "cash and cash equivalents at the end of the period",
            "cash and cash equivalents at end of the year",
            "cash and cash equivalents at the end of the year",
        ),
    ),
)

CONCEPTS_BY_KEY: dict[str, Concept] = {concept.key: concept for concept in CONCEPTS}

_INDEX: dict[tuple[StatementType, str], Concept] = {}
_NEGATIVE_WORDING: set[tuple[StatementType, str]] = set()
for _concept in CONCEPTS:
    for _label in (*_concept.labels, *_concept.negative_labels):
        for _statement_type in _concept.statement_types:
            _key = (_statement_type, normalize_label(_label))
            if _key in _INDEX and _INDEX[_key] is not _concept:
                raise RuntimeError(f"label '{_label}' maps to two concepts")
            _INDEX[_key] = _concept
            if _label in _concept.negative_labels:
                _NEGATIVE_WORDING.add(_key)


def lookup(statement_type: StatementType, label: str) -> Concept | None:
    return _INDEX.get((statement_type, normalize_label(label)))


def requires_negative(statement_type: StatementType, label: str, concept: Concept) -> bool:
    """Whether the value under this label must be printed negative."""
    return concept.outflow or (statement_type, normalize_label(label)) in _NEGATIVE_WORDING
