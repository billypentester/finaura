"""The fact sheet's figure index: what each figure the sheet writes measures.

The sheet is text for the model; the index is the same figures as data, built
as the sheet is written, so the answer checker can tell not only whether a
number appears in the sheet but what it is: its metric (a *subject*), unit,
period, company, model and case, and, for a value set against the price,
whether it is above or below it.

Subjects are a fixed vocabulary shared by both sides: the sheet tags each
figure with the subjects it measures, and the checker recognises the same
subjects in an answer's wording. A figure with no subject is never judged for
attribution, only for being in the sheet.
"""

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum

from finura.financials.fiscal import fiscal_year
from finura.valuation.fcf import BASE_NAMES, BaseMethod
from finura.valuation.intrinsic import Model, Scenario


class SheetUnit(StrEnum):
    PKR = "pkr"
    """A price or a per-share amount, in rupees."""
    PKR_MILLIONS = "pkr_millions"
    SHARES_MILLIONS = "shares_millions"
    PERCENT = "percent"
    TIMES = "times"
    NUMBER = "number"


class Direction(StrEnum):
    ABOVE = "above"
    BELOW = "below"


@dataclass(frozen=True)
class PeriodToken:
    """A period an answer or a figure names: a fiscal label, or a date."""

    fiscal_year: int | None = None
    part: str | None = None
    """"Q3", "9M"; none for the whole year (or when not said)."""
    day: date | None = None

    def compatible(self, other: "PeriodToken") -> bool | None:
        """Whether two tokens can name the same period; ``None`` when they are of
        different kinds (a fiscal label against a date) and cannot be compared."""
        if self.day is not None and other.day is not None:
            return self.day == other.day
        if self.fiscal_year is not None and other.fiscal_year is not None:
            if self.fiscal_year != other.fiscal_year:
                return False
            return self.part is None or other.part is None or self.part == other.part
        return None


_PART = r"(Q[1-4]|\d{1,2}M)"
_FISCAL = re.compile(rf"\bFY\s?(\d{{4}})(?:\s+{_PART})?\b|\b{_PART}\s+FY\s?(\d{{4}})\b")
_DAY = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")


def period_tokens(text: str) -> frozenset[PeriodToken]:
    """The fiscal labels and dates ``text`` names."""
    tokens: set[PeriodToken] = set()
    for match in _FISCAL.finditer(text):
        year, part, part_first, year_after = match.groups()
        tokens.add(PeriodToken(fiscal_year=int(year or year_after), part=part or part_first))
    for match in _DAY.finditer(text):
        try:
            tokens.add(PeriodToken(day=date(*(int(g) for g in match.groups()))))
        except ValueError:
            continue  # not a calendar date, so not a period
    return frozenset(tokens)


def figure_period_tokens(label: str, year_end_month: int) -> frozenset[PeriodToken]:
    """A figure's period tokens; a dated period also names its fiscal year, so an answer
    calling a trailing figure to 2026-03-31 "FY2025" does not match it."""
    tokens = period_tokens(label)
    if any(t.fiscal_year is not None for t in tokens):
        return tokens
    years = {
        PeriodToken(fiscal_year=fiscal_year(t.day, year_end_month))
        for t in tokens
        if t.day is not None
    }
    return tokens | years


@dataclass(frozen=True)
class SheetFigure:
    """One figure as the fact sheet writes it."""

    written: str
    """Exactly as in the sheet, e.g. "9.69x" or "PKR 27,474.0m"."""
    value: Decimal
    """The number written, in the sheet's units (amounts in PKR millions)."""
    unit: SheetUnit
    label: str
    """What it is, in the sheet's words."""
    subjects: frozenset[str] = frozenset()
    period: str | None = None
    periods: frozenset[PeriodToken] = frozenset()
    entity: str | None = None
    """The company's symbol (a peer's for peer figures)."""
    model: Model | None = None
    scenario: Scenario | None = None
    direction: Direction | None = None
    """For a value set against the price: whether it is above or below."""
    sensitivity: bool = False
    """A cell of a sensitivity table: how a value moves, not a value of the model."""
    dcf_base: BaseMethod | None = None
    """A discounted cash flow figure's free cash flow base."""
    alternative: bool = False
    """A figure of an alternative free cash flow base: for comparison, not the model's value."""

    @property
    def description(self) -> str:
        parts = [self.label]
        if self.alternative and self.dcf_base is not None:
            parts.append(f"{BASE_NAMES[self.dcf_base].lower()} base, for comparison only")
        if self.scenario is not None:
            parts.append(f"{self.scenario.value} case")
        if self.period:
            parts.append(self.period)
        if self.entity:
            parts.insert(0, self.entity)
        return f"{', '.join(parts)}: {self.written}"


@dataclass(frozen=True)
class FactSheet:
    """The sheet the model reads, and the index of its figures."""

    text: str
    figures: tuple[SheetFigure, ...]
    entities: tuple[str, ...] = ()
    """The symbols the sheet covers: the company first, then its peers."""


@dataclass(frozen=True)
class Subject:
    name: str
    """How a check message names it."""
    pattern: re.Pattern[str]
    """How an answer words it."""
    units: frozenset[SheetUnit]
    """The units a figure of this subject is written in. Wording beside a figure in
    another unit ("revenue grew 17.6%") is not taken as naming that figure."""


def _subject(name: str, pattern: str, *units: SheetUnit) -> Subject:
    return Subject(name, re.compile(pattern, re.IGNORECASE), frozenset(units))


_PCT, _X, _PKR, _PKR_M = (
    SheetUnit.PERCENT,
    SheetUnit.TIMES,
    SheetUnit.PKR,
    SheetUnit.PKR_MILLIONS,
)
_PE = r"(?:\bp\s*/\s*e\b|\bpe ratio\b|price[- ]to[- ]earnings|price\s*/\s*earnings)"

SUBJECTS: dict[str, Subject] = {
    "pe_trailing": _subject(
        "P/E (trailing twelve months)",
        rf"(?:trailing(?:[- ]twelve[- ]months?)?|\bttm)\s+{_PE}|{_PE}\s*\((?:ttm|trailing)",
        _X,
    ),
    "pe_annual": _subject(
        "P/E (last fiscal year)",
        rf"(?:last )?fiscal[- ]year\s+{_PE}|{_PE}\s*(?:\((?:last )?fiscal year|"
        r"(?:on|for) (?:the )?last fiscal year)",
        _X,
    ),
    "pe": _subject("P/E", rf"{_PE}|earnings multiple", _X),
    "price_to_book": _subject(
        "price to book", r"price[- ]to[- ]book|price\s*/\s*book|\bp\s*/\s*b\b|\bpb ratio\b", _X
    ),
    "ev_to_ebitda": _subject(
        "EV / EBITDA", r"\bev\s*/\s*ebitda\b|\bev[- ]to[- ]ebitda\b|enterprise value", _X
    ),
    "dividend_yield": _subject("dividend yield", r"\byield\b", _PCT),
    "market_cap": _subject("market capitalisation", r"market cap(?:itali[sz]ation)?", _PKR_M),
    "share_price": _subject(
        "share price",
        r"share price|stock price|closing price|last close|closed at|market price"
        r"|(?:run's|current|latest) (?:share )?price",
        _PKR,
    ),
    "price_gap": _subject(
        "gap to the price",
        r"\bupside\b|\bdownside\b|(?:above|below) (?:the |its )?(?:run's |share |market |current )?"
        r"price",
        _PCT,
    ),
    "dcf": _subject(
        "discounted cash flow", r"\bdcf\b|discounted[- ]cash[- ]flow", _PKR, _PKR_M, _PCT
    ),
    "ddm": _subject("dividend discount", r"\bddm\b|dividend[- ]discount", _PKR, _PCT),
    "intrinsic": _subject(
        "intrinsic value", r"intrinsic value|fair value|valuation models?", _PKR, _PCT
    ),
    "cost_of_equity": _subject(
        "cost of equity", r"cost of equity|discount rate|required return", _PCT
    ),
    "terminal_growth": _subject(
        "terminal growth", r"terminal growth|long[- ]term growth|perpetual growth", _PCT
    ),
    "growth_rate": _subject(
        "forecast growth",
        r"(?:forecast|explicit|near[- ]term|five[- ]year|5[- ]year) growth"
        r"|growth (?:rate|assumption)",
        _PCT,
    ),
    "payout": _subject("payout", r"payout", _PCT),
    "terminal_value": _subject("terminal value", r"terminal value", _PCT, _PKR, _PKR_M),
    "present_value": _subject("present value", r"present value", _PKR, _PKR_M),
    "eps": _subject("EPS", r"\beps\b|earnings per share", _PKR),
    "revenue": _subject("revenue", r"\brevenues?\b|\bsales\b|\bturnover\b", _PKR_M),
    "cost_of_sales": _subject("cost of sales", r"cost of (?:sales|goods sold|revenue)", _PKR_M),
    "gross_margin": _subject("gross margin", r"gross (?:profit )?margin", _PCT),
    "operating_margin": _subject("operating margin", r"operating (?:profit )?margin", _PCT),
    "pretax_margin": _subject("pre-tax margin", r"pre-?tax (?:profit )?margin", _PCT),
    "net_margin": _subject("net margin", r"net (?:profit )?margin", _PCT),
    "effective_tax_rate": _subject("effective tax rate", r"(?:effective )?tax rate", _PCT),
    "interest_coverage": _subject("interest coverage", r"interest cover(?:age)?", _X),
    "return_on_equity": _subject(
        "return on equity", r"return on (?:average )?equity|\broe\b", _PCT
    ),
    "return_on_assets": _subject(
        "return on assets", r"return on (?:average )?assets|\broa\b", _PCT
    ),
    "gross_profit": _subject("gross profit", r"gross profit(?! margin)", _PKR_M),
    "operating_profit": _subject("operating profit", r"operating profit(?! margin)", _PKR_M),
    "profit_before_tax": _subject(
        "profit before tax",
        r"profit before (?:levies and )?(?:income )?tax|pre-?tax profit",
        _PKR_M,
    ),
    "profit_after_tax": _subject(
        "profit after tax",
        r"profit after tax|net profit(?! margin)|net income|\bpat\b|net earnings",
        _PKR_M,
    ),
    "free_cash_flow": _subject("free cash flow", r"free cash flow|\bfcf\b", _PKR_M),
    "operating_cash_flow": _subject(
        "operating cash flow",
        r"operating cash flow|cash (?:flow )?from operati(?:ons|ng activities)",
        _PKR_M,
    ),
    "capex": _subject("capital expenditure", r"capital expenditure|\bcapex\b", _PKR_M),
    "net_debt": _subject("net debt", r"net debt|net cash\b", _PKR_M),
    "borrowings": _subject("borrowings", r"borrowings|\bdebt\b", _PKR_M),
    "cash": _subject("cash and bank balances", r"cash and bank|cash balances?", _PKR_M),
    "total_assets": _subject("total assets", r"total assets", _PKR_M),
    "total_equity": _subject(
        "total equity",
        r"total equity(?! and liabilities)|shareholders'? equity|book value(?! per share)",
        _PKR_M,
    ),
    "dividend_per_share": _subject(
        "dividend per share", r"dividends? per share|\bdps\b|dividends? of pkr", _PKR
    ),
    "dividend_cover": _subject("dividend cover", r"dividend cover", _X),
    "dividends_paid": _subject("dividends paid", r"dividends paid", _PKR_M),
    "finance_costs": _subject("finance costs", r"finance costs?|interest expense", _PKR_M),
    "current_ratio": _subject("current ratio", r"current ratio", _X),
}

# What each sheet figure measures, by statement line, metric and multiple. A line or metric
# missing here is tagged with its own key: still a known subject, so a figure of it called
# something else ("gross margin" for gross-profit growth) is reported.
STATEMENT_SUBJECTS: dict[str, frozenset[str]] = {
    concept: frozenset(subjects)
    for concept, subjects in {
        "revenue": {"revenue"},
        "gross_profit": {"gross_profit"},
        "operating_profit": {"operating_profit"},
        "profit_before_tax": {"profit_before_tax"},
        "profit_before_levies_and_income_tax": {"profit_before_tax"},
        "cost_of_sales": {"cost_of_sales"},
        "profit_after_tax": {"profit_after_tax"},
        "eps_basic": {"eps"},
        "eps_diluted": {"eps"},
        "eps_basic_and_diluted": {"eps"},
        "eps_trailing_twelve_months": {"eps"},
        "finance_costs": {"finance_costs"},
        "finance_costs_paid": {"finance_costs"},
        "net_cash_from_operating_activities": {"operating_cash_flow"},
        "capital_expenditure": {"capex"},
        "cash_and_bank_balances": {"cash"},
        "total_assets": {"total_assets"},
        "total_equity": {"total_equity"},
        "long_term_borrowings": {"borrowings"},
        "short_term_borrowings": {"borrowings"},
        "current_portion_of_long_term_borrowings": {"borrowings"},
        "dividends_paid": {"dividends_paid"},
    }.items()
}
METRIC_SUBJECTS: dict[str, frozenset[str]] = {
    key: frozenset(subjects)
    for key, subjects in {
        "gross_margin": {"gross_margin"},
        "operating_margin": {"operating_margin"},
        "pretax_margin": {"pretax_margin"},
        "net_margin": {"net_margin"},
        "effective_tax_rate": {"effective_tax_rate"},
        "interest_coverage": {"interest_coverage"},
        "return_on_assets": {"return_on_assets"},
        "return_on_equity": {"return_on_equity"},
        "gross_borrowings": {"borrowings"},
        "net_debt": {"net_debt"},
        "net_debt_after_short_term_investments": {"net_debt"},
        "free_cash_flow": {"free_cash_flow"},
        "current_ratio": {"current_ratio"},
    }.items()
}
VALUATION_SUBJECTS: dict[str, frozenset[str]] = {
    key: frozenset(subjects)
    for key, subjects in {
        "pe_trailing": {"pe", "pe_trailing"},
        "pe_last_fiscal_year": {"pe", "pe_annual"},
        "price_to_book": {"price_to_book"},
        "market_capitalisation": {"market_cap"},
        "dividend_yield_trailing": {"dividend_yield"},
        "ev_to_ebitda": {"ev_to_ebitda"},
    }.items()
}
MODEL_SUBJECTS = {Model.DCF: "dcf", Model.DDM: "ddm"}


def statement_subjects(concept: str) -> frozenset[str]:
    return STATEMENT_SUBJECTS.get(concept, frozenset({concept}))


def metric_subjects(key: str) -> frozenset[str]:
    return METRIC_SUBJECTS.get(key, frozenset({key}))


CLOSED_SUBJECTS = frozenset(
    {
        "pe_trailing",
        "pe_annual",
        "pe",
        "price_to_book",
        "ev_to_ebitda",
        "dividend_yield",
        "market_cap",
        "share_price",
        "price_gap",
        "dcf",
        "ddm",
        "intrinsic",
        "cost_of_equity",
        "terminal_growth",
        "growth_rate",
        "payout",
        "terminal_value",
        "present_value",
    }
)
"""Subjects the sheet tags on every figure that has them (valuation, models, assumptions,
dividends), so a figure without the tag is not one of them, even if it has no tags."""
