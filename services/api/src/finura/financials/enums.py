from enum import StrEnum


class PeriodType(StrEnum):
    """Reporting period shape.

    ``quarter`` is a discrete three-month period (Q1 included); ``year_to_date``
    is a cumulative interim period longer than a quarter (6M, 9M); ``annual`` is a
    full fiscal year; ``instant`` is a point-in-time balance.
    """

    INSTANT = "instant"
    QUARTER = "quarter"
    YEAR_TO_DATE = "year_to_date"
    ANNUAL = "annual"


class StatementType(StrEnum):
    FINANCIAL_POSITION = "financial_position"
    PROFIT_OR_LOSS = "profit_or_loss"
    COMPREHENSIVE_INCOME = "comprehensive_income"
    CASH_FLOWS = "cash_flows"
    CHANGES_IN_EQUITY = "changes_in_equity"
    NOTES = "notes"
    OTHER_DISCLOSURE = "other_disclosure"


class StatementScope(StrEnum):
    """Pakistani filings label standalone statements as "unconsolidated"."""

    UNCONSOLIDATED = "unconsolidated"
    CONSOLIDATED = "consolidated"


class FactUnit(StrEnum):
    MONETARY = "monetary"
    MONETARY_PER_SHARE = "monetary_per_share"
    SHARES = "shares"
    PERCENT = "percent"
    RATIO = "ratio"
    COUNT = "count"
    TONNES = "tonnes"


MONETARY_UNITS = frozenset({FactUnit.MONETARY, FactUnit.MONETARY_PER_SHARE})


class ExtractionMethod(StrEnum):
    PDF_TEXT = "pdf_text"
    PDF_TABLE = "pdf_table"
    OCR = "ocr"
    MANUAL_ENTRY = "manual_entry"
    FIXTURE = "fixture"
