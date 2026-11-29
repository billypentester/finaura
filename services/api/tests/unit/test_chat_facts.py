"""The fact sheet's valuation context, on a SYNTHETIC brief."""

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

from finura.briefs.schemas import (
    BriefCompany,
    BriefCoverage,
    BriefPeer,
    BriefValuation,
    BriefValuationItem,
    BriefValuationYear,
    CompanyBriefRead,
    ScopeBasis,
)
from finura.calculations.definitions import MetricUnit
from finura.calculations.engine import MetricStatus
from finura.chat.facts import NO_INTRINSIC_VALUE, fact_sheet
from finura.financials.enums import StatementScope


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
        scope_basis=ScopeBasis.MORE_VERIFIED_FACTS,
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
