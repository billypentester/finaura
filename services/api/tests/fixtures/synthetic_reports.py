"""SYNTHETIC interim report content for a fictional company.

Figures are invented and internally consistent (the balance sheet balances,
gross profit equals revenue less cost of sales, cash reconciles) so that
validation tests can break exactly one thing at a time. They are not, and must
never be presented as, figures of any real company.
"""

from dataclasses import replace

from tests.fixtures.pdf_builder import Document, GroupHeader, Page, Row, Statement

YEARS = (("2025",), ("2024",), ("2025",), ("2024",))

PROFIT_OR_LOSS = Statement(
    title="Condensed Interim Unconsolidated Statement of Profit or Loss (Unaudited)",
    group_headers=(
        GroupHeader("Quarter ended September 30,", 0, 1),
        GroupHeader("Nine months ended September 30,", 2, 3),
    ),
    column_headers=YEARS,
    rows=(
        Row("Turnover - net", ("40,000", "35,000", "120,000", "100,000"), note="5"),
        Row("Cost of sales", ("(25,000)", "(22,000)", "(75,000)", "(64,000)"), note="6"),
        Row("Gross profit", ("15,000", "13,000", "45,000", "36,000")),
        Row("Distribution cost", ("(2,000)", "(1,800)", "(6,000)", "(5,400)")),
        Row("Administrative expenses", ("(1,000)", "(900)", "(3,000)", "(2,700)")),
        Row("Other income", ("500", "-", "1,500", "1,200")),
        Row("Finance cost", ("(500)", "(300)", "(1,500)", "(1,100)")),
        Row("Profit before taxation", ("12,000", "10,000", "36,000", "28,000")),
        Row("Taxation", ("(4,000)", "(3,500)", "(12,000)", "(9,800)"), note="7"),
        Row("Profit after taxation", ("8,000", "6,500", "24,000", "18,200")),
        Row(
            "Earnings per share - basic and diluted (Rupees)",
            ("5.50", "4.47", "16.50", "12.51"),
        ),
    ),
)

FINANCIAL_POSITION = Statement(
    title="Condensed Interim Unconsolidated Statement of Financial Position",
    column_headers=(
        ("(Unaudited)", "September 30,", "2025"),
        ("(Audited)", "December 31,", "2024"),
    ),
    rows=(
        Row("ASSETS"),
        Row("Property, plant and equipment", ("150,000", "140,000"), note="8"),
        Row("Stock in trade", ("30,000", "25,000")),
        Row("Trade debts", ("20,000", "15,000")),
        Row("Cash and bank balances", ("50,000", "45,000")),
        Row("Total assets", ("250,000", "225,000")),
        Row("EQUITY AND LIABILITIES"),
        Row("Share capital", ("10,000", "10,000")),
        Row("Total equity", ("130,000", "115,000")),
        Row("Total liabilities", ("120,000", "110,000")),
        Row("Total equity and liabilities", ("250,000", "225,000")),
    ),
)

CASH_FLOWS = Statement(
    title="Condensed Interim Unconsolidated Statement of Cash Flows (Unaudited)",
    group_headers=(GroupHeader("Nine months ended September 30,", 0, 1),),
    column_headers=(("2025",), ("2024",)),
    rows=(
        Row("Net cash generated from operating activities", ("30,000", "25,000")),
        Row("Investment in Synthetic Subsidiary Limited", ("(2,000)", "(1,500)")),
        Row("Net cash used in investing activities", ("(15,000)", "(12,000)")),
        Row("Net cash (used in) / generated from financing activities", ("(10,000)", "(8,000)")),
        Row("Net increase / (decrease) in cash and cash equivalents", ("5,000", "5,000")),
        Row("Cash and cash equivalents at beginning of the period", ("45,000", "38,000")),
        Row("Cash and cash equivalents at end of the period", ("50,000", "43,000")),
    ),
)


def consolidated(statement: Statement) -> Statement:
    return replace(statement, title=statement.title.replace("Unconsolidated", "Consolidated"))


def quarterly_report(*, extra_pages: tuple[Page, ...] = ()) -> Document:
    return Document(
        pages=(
            Page(free_text=("Condensed Interim Financial Statements", "SYNTHETIC")),
            Page(statements=(FINANCIAL_POSITION,)),
            Page(statements=(PROFIT_OR_LOSS,)),
            Page(statements=(CASH_FLOWS,)),
            *extra_pages,
        )
    )
