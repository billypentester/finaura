"""The fact sheet, on a SYNTHETIC brief."""

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

from finura.briefs.schemas import (
    BriefCompany,
    BriefCoverage,
    BriefLine,
    BriefMetric,
    BriefMetrics,
    BriefPeer,
    BriefStatement,
    BriefValuation,
    BriefValuationItem,
    BriefValuationYear,
    BriefValue,
    CompanyBriefRead,
    ScopeBasis,
    ValueBasis,
)
from finura.calculations.definitions import Category, MetricUnit
from finura.calculations.engine import MetricStatus
from finura.chat.facts import NO_INTRINSIC_VALUE, PERIOD_LABELS, fact_sheet, plain_reason
from finura.financials.enums import FactUnit, PeriodType, StatementScope
from finura.financials.fiscal import Frequency
from finura.financials.schemas import ColumnRead
from finura.financials.statements import Emphasis, StatementKind


def item(key: str, value: str | None, *, unit: MetricUnit = MetricUnit.TIMES) -> BriefValuationItem:
    return BriefValuationItem(
        key=key,
        name={
            "pe_trailing": "P/E (trailing twelve months)",
            "pe_last_fiscal_year": "P/E (last fiscal year)",
        }.get(key, key),
        unit=unit,
        status=MetricStatus.BLOCKED if value is None else MetricStatus.COMPUTED,
        value=None if value is None else Decimal(value),
        reason="no verified share_capital" if value is None else None,
        provisional=False,
    )


def valuation(*items: BriefValuationItem) -> BriefValuation:
    return BriefValuation(
        run_id=uuid.uuid4(),
        valuation_version="val-0.2.0",
        price_date=date(2026, 11, 27),
        price=Decimal(300),
        latest_is_current=True,
        items=list(items),
    )


def year(label: str, pe: str | None, pb: str | None) -> BriefValuationYear:
    return BriefValuationYear(
        fiscal_year=label,
        period_end=date(int(label[2:]), 6, 30),
        price_date=date(int(label[2:]), 6, 30),
        price=Decimal(100),
        items=[item("pe_last_fiscal_year", pe), item("price_to_book", pb)],
    )


def brief() -> CompanyBriefRead:
    return CompanyBriefRead(
        brief_version="brief-0.3.1",
        scope_basis=ScopeBasis.LATEST_VERIFIED,
        coverage=BriefCoverage(
            verified_facts=0, latest_period_end=None, pending_review=0, blocked=0, documents=0
        ),
        dividend_source="owner_market_database",
        dividends=[],
        disclaimer="Research data, not investment advice.",
        company=BriefCompany(
            symbol="SYNTH",
            name="Synthetic Exploration Limited",
            sector_code="OIL",
            sector_name="Oil and gas exploration",
            fiscal_year_end_month=6,
            reporting_currency="PKR",
            face_value=Decimal(10),
        ),
        statement_scope=StatementScope.UNCONSOLIDATED,
        currency="PKR",
        price=None,
        valuation=valuation(item("pe_trailing", "5.5"), item("price_to_book", "0.88")),
        valuation_models=None,
        valuation_history=[
            year("FY2026", "5.94", "0.95"),
            year("FY2025", "2.5", None),
            year("FY2024", "4", None),
        ],
        peers=[
            BriefPeer(
                symbol="PEER1",
                name="Peer One",
                statement_scope=StatementScope.UNCONSOLIDATED,
                valuation=valuation(item("pe_trailing", "9.9"), item("price_to_book", None)),
            ),
            BriefPeer(
                symbol="PEER2",
                name="Peer Two",
                statement_scope=StatementScope.CONSOLIDATED,
                valuation=None,
            ),
        ],
        metrics=None,
        statements=[],
        dividend_analysis=None,
        caveats=[],
        generated_at=datetime(2026, 11, 30, tzinfo=UTC),
    )


def test_peers_history_and_the_comparison_finura_worked_out() -> None:
    sheet = fact_sheet(brief())

    assert NO_INTRINSIC_VALUE in sheet
    assert (
        "- PEER1 (unconsolidated, close of 2026-11-27): P/E (trailing twelve months) 9.90x" in sheet
    )
    assert "- PEER2: no valuation run" in sheet
    assert "- FY2025 (close of 2025-06-30, PKR 100.00): P/E (last fiscal year) 2.50x" in sheet
    assert "price_to_book not available" in sheet
    assert (
        "- P/E (trailing twelve months): 5.50x now; own past fiscal year ends (FY2024 to FY2026) "
        "2.50x to 5.94x, now above 2 of those 3; the lowest of 2 with its sector peers"
    ) in sheet
    # Only one year has a price to book, and no peer has one.
    assert sheet.endswith(
        "- Price to book: 0.88x now; own past fiscal year ends (FY2026) 0.95x, "
        "now above 0 of those 1"
    )


def test_reasons_name_lines_and_spell_out_periods() -> None:
    assert plain_reason(
        "trailing EPS to 2025-03-31 needs the year to date: no verified eps_basic annual "
        "2024-01-01..2024-12-31"
    ) == (
        "trailing EPS to 2025-03-31 needs the year to date: no verified earnings per share, "
        "basic for the year to 2024-12-31"
    )
    assert plain_reason("no verified long_term_borrowings at 2026-09-30") == (
        "no verified long-term borrowings at 2026-09-30"
    )
    assert plain_reason("no verified capital_expenditure year_to_date 2025-07-01..2026-03-31") == (
        "no verified capital expenditure for 2025-07-01 to 2026-03-31"
    )
    # A key no statement line names is still made readable.
    assert plain_reason("no verified some_new_concept") == "no verified some new concept"


def metric(name: str, end: date, value: str = "0.25") -> BriefMetric:
    return BriefMetric(
        key=name,
        name=name,
        category=Category.PROFITABILITY,
        unit=MetricUnit.RATIO,
        period_type=PeriodType.QUARTER,
        period_start=None,
        period_end=end,
        period_label=f"to {end}",
        value=Decimal(value),
        provisional=False,
    )


def test_metrics_last_calculable_long_ago_are_listed_apart() -> None:
    synthetic = brief().model_copy(
        update={
            "metrics": BriefMetrics(
                run_id=uuid.uuid4(),
                calculation_version="calc-0.2.0",
                created_at=datetime(2026, 11, 30, tzinfo=UTC),
                latest_is_current=True,
                items=[
                    metric("Gross margin", date(2026, 9, 30)),
                    metric("Free cash flow margin", date(2025, 9, 30)),
                    metric("Operating margin", date(2019, 3, 31), "0.52"),
                ],
            )
        }
    )
    sheet = fact_sheet(synthetic)

    latest, older = sheet.split("Metrics with no value for a recent period")
    assert "- Gross margin (to 2026-09-30): 25.00%" in latest
    assert "- Free cash flow margin (to 2025-09-30): 25.00%" in latest  # a year old: still recent
    assert "Operating margin" not in latest
    assert "- Operating margin (to 2019-03-31): 52.00%" in older


def column(label: str, end: date, period_type: PeriodType) -> ColumnRead:
    return ColumnRead(label=label, period_type=period_type, period_start=None, period_end=end)


def cash_flow(frequency: Frequency, columns: list[ColumnRead], values: list[str]) -> BriefStatement:
    return BriefStatement(
        statement=StatementKind.CASH_FLOW,
        title="Cash flow",
        frequency=frequency,
        columns=columns,
        lines=[
            BriefLine(
                key="net_cash_from_operating_activities",
                label="Net cash from operating activities",
                section=None,
                emphasis=Emphasis.TOTAL,
                values=[
                    BriefValue(
                        value=Decimal(value) * 1_000_000,
                        unit=FactUnit.MONETARY,
                        basis=ValueBasis.VERIFIED,
                        fact_id=None,
                        document_id=None,
                        page_number=None,
                        source=None,
                        scope_confirmed=None,
                    )
                    for value in values
                ],
            )
        ],
    )


def test_quarterly_columns_repeating_a_fiscal_year_are_left_to_the_annual_view() -> None:
    year_end, last_year_end = date(2026, 6, 30), date(2025, 6, 30)
    synthetic = brief().model_copy(
        update={
            "coverage": BriefCoverage(
                verified_facts=2,
                latest_period_end=date(2026, 9, 30),
                pending_review=0,
                blocked=0,
                documents=1,
            ),
            "statements": [
                cash_flow(
                    Frequency.ANNUAL,
                    [
                        column("FY2026", year_end, PeriodType.ANNUAL),
                        column("FY2025", last_year_end, PeriodType.ANNUAL),
                    ],
                    ["160", "40"],
                ),
                # The cumulative view: the fiscal year, then the quarter after it.
                cash_flow(
                    Frequency.QUARTERLY,
                    [
                        column("FY2026", year_end, PeriodType.ANNUAL),
                        column("FY2027 Q1", date(2026, 9, 30), PeriodType.QUARTER),
                    ],
                    ["160", "25"],
                ),
            ],
        }
    )
    sheet = fact_sheet(synthetic)

    assert PERIOD_LABELS in sheet
    assert "Latest verified figures: to 2026-09-30." in sheet
    assert (
        "Cash flow, annual (PKR m unless stated)\n"
        "Net cash from operating activities: FY2026 160.0; FY2025 40.0"
    ) in sheet
    assert (
        "Cash flow, quarterly (PKR m unless stated)\n"
        "Net cash from operating activities: FY2027 Q1 25.0"
    ) in sheet
