"""Standard statement and metric tables, on SYNTHETIC documents and a MOCKED source."""

from datetime import date
from decimal import Decimal

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from finura.calculations import service as calculations
from finura.calculations.definitions import GROWTH, METRICS
from finura.companies.models import Company
from finura.financials.enums import PeriodType, StatementScope, StatementType
from finura.financials.fiscal import Frequency
from finura.financials.statements import Cell, StatementKind, StatementTable, build_statement
from finura.ingestion import review
from finura.ingestion.models import CandidateStatus, IngestionJob
from finura.observations import service as observations
from tests.fixtures.external_pages import ta_page
from tests.fixtures.synthetic_reports import quarterly_report
from tests.integration.conftest import ACTOR, Pipeline

pytestmark = pytest.mark.integration

UNCONSOLIDATED = StatementScope.UNCONSOLIDATED


def _period(fiscal_year: int, fiscal_period: str, **amounts: object) -> dict[str, object]:
    return {
        "company_id": "SYNTH",
        "fiscal_year": fiscal_year,
        "fiscal_period": fiscal_period,
        **amounts,
    }


# Agrees with the report's Q3 2025 figures (so the source is evidently unconsolidated)
# and adds a quarter and a year the report does not cover.
VENDOR_PAGE = ta_page(
    incomeStatements=[
        _period(
            2025,
            "Q3",
            revenue=40_000_000,
            gross_profit=15_000_000,
            profit_after_tax=8_000_000,
            taxation=-4_000_000,
        ),
        _period(2025, "Q2", revenue=38_000_000),
        _period(2024, "FY", revenue=140_000_000),
    ]
)


@pytest.fixture
def report(pipeline: Pipeline) -> IngestionJob:
    job = pipeline.ingest(quarterly_report())
    for statement in (
        StatementType.PROFIT_OR_LOSS,
        StatementType.FINANCIAL_POSITION,
        StatementType.CASH_FLOWS,
    ):
        for candidate in pipeline.candidates(
            job, statement_type=statement, status=CandidateStatus.PENDING_REVIEW
        ):
            review.approve_candidate(
                pipeline.session, candidate.id, actor=ACTOR, note="test", acknowledge_warnings=True
            )
    observations.refresh_observations(
        pipeline.session,
        "SYNTH",
        "tickeranalysts",
        settings=pipeline.settings,
        actor=ACTOR,
        transport=httpx.MockTransport(lambda _: httpx.Response(200, text=VENDOR_PAGE)),
    )
    return job


def _build(
    pipeline: Pipeline,
    kind: StatementKind,
    frequency: Frequency,
    scope: StatementScope = UNCONSOLIDATED,
) -> StatementTable:
    company = pipeline.session.scalar(select(Company).where(Company.symbol == "SYNTH"))
    assert company is not None
    return build_statement(
        pipeline.session, company, kind, scope=scope, frequency=frequency, periods=8
    )


def _line(table: StatementTable, key: str) -> list[Cell | None]:
    (line,) = [line for section in table.sections for line in section.lines if line.line.key == key]
    return line.cells


def _present(cell: Cell | None) -> Cell:
    assert cell is not None
    return cell


@pytest.mark.usefixtures("report")
def test_quarterly_income_statement_prefers_facts_and_falls_back_to_third_party(
    pipeline: Pipeline,
) -> None:
    table = _build(pipeline, StatementKind.INCOME_STATEMENT, Frequency.QUARTERLY)
    assert [c.label for c in table.columns] == ["FY2025 Q3", "FY2025 Q2", "FY2024 Q3"]

    q3, q2, prior = _line(table, "revenue")
    assert _present(q3).fact is not None
    assert (_present(q3).value, _present(q3).third_party) == (Decimal(40_000_000), None)
    vendor = _present(q2).third_party
    assert _present(q2).fact is None
    assert vendor is not None
    assert (_present(q2).value, vendor.source.code) == (Decimal(38_000_000), "tickeranalysts")
    assert vendor.scope_confirmed
    assert _present(prior).fact is not None  # the comparative column

    # The report prints EPS "basic and diluted": it fills both lines.
    basic = _line(table, "eps_basic")[0]
    assert _present(basic).value == Decimal("5.50")
    assert _line(table, "eps_diluted")[0] == basic
    assert _line(table, "operating_profit") == [None, None, None]  # not reported: stays empty


@pytest.mark.usefixtures("report")
def test_metrics_use_the_same_third_party_figures_and_are_provisional(
    pipeline: Pipeline,
) -> None:
    run, _ = calculations.run_calculations(
        pipeline.session, company_symbol="SYNTH", scope=UNCONSOLIDATED, actor=ACTOR
    )
    by_key = {(v.metric_key, v.period_type, v.period_end): v for v in run.values if v.period_end}
    # Q3 revenue is verified; Q2 is only the vendor's (as in the statement table).
    growth = by_key[("revenue_growth_qoq", PeriodType.QUARTER, date(2025, 9, 30))]
    assert growth.provisional
    assert growth.value == (Decimal(40_000_000) / Decimal(38_000_000) - 1).quantize(
        Decimal("1e-10")
    )
    current, base = growth.inputs
    assert (current["fact_ids"] != [], current["observation_ids"]) == (True, [])
    assert (base["fact_ids"], base["third_party_sources"]) == ([], ["tickeranalysts"])

    margin = by_key[("gross_margin", PeriodType.QUARTER, date(2025, 9, 30))]
    assert (margin.status.value, margin.provisional) == ("computed", False)
    assert run.provisional_count == sum(v.provisional for v in run.values) > 0

    # Nothing stands in for the other scope: the source evidently reports this one.
    consolidated, _ = calculations.run_calculations(
        pipeline.session, company_symbol="SYNTH", scope=StatementScope.CONSOLIDATED, actor=ACTOR
    )
    assert consolidated.computed_count == 0


@pytest.mark.usefixtures("report")
def test_annual_view_and_other_scope(pipeline: Pipeline) -> None:
    annual = _build(pipeline, StatementKind.INCOME_STATEMENT, Frequency.ANNUAL)
    assert [c.label for c in annual.columns] == ["FY2024"]
    (revenue,) = _line(annual, "revenue")
    assert _present(revenue).third_party is not None

    # The source evidently reports unconsolidated figures: none stand in for consolidated ones.
    consolidated = _build(
        pipeline, StatementKind.INCOME_STATEMENT, Frequency.ANNUAL, StatementScope.CONSOLIDATED
    )
    assert consolidated.columns == []


@pytest.mark.usefixtures("report")
def test_balance_sheet_and_cumulative_cash_flow_columns(pipeline: Pipeline) -> None:
    annual = _build(pipeline, StatementKind.BALANCE_SHEET, Frequency.ANNUAL)
    assert [(c.label, c.period_end) for c in annual.columns] == [("FY2024", date(2024, 12, 31))]
    quarterly = _build(pipeline, StatementKind.BALANCE_SHEET, Frequency.QUARTERLY)
    assert [c.label for c in quarterly.columns] == ["FY2025 Q3", "FY2024"]

    cash = _build(pipeline, StatementKind.CASH_FLOW, Frequency.QUARTERLY)
    assert [(c.label, c.period_type) for c in cash.columns] == [
        ("FY2025 9M", PeriodType.YEAR_TO_DATE),
        ("FY2024 9M", PeriodType.YEAR_TO_DATE),
    ]
    # Opening cash is the balance the day before the period starts.
    opening = _line(cash, "cash_and_cash_equivalents_opening")[0]
    assert _present(opening).value == Decimal(45_000_000)
    closing = _line(cash, "cash_and_cash_equivalents_closing")[0]
    assert _present(closing).value == Decimal(50_000_000)
    assert _build(pipeline, StatementKind.CASH_FLOW, Frequency.ANNUAL).columns == []


def test_statement_and_metric_table_api(client: TestClient, report: IngestionJob) -> None:
    url = "/api/v1/companies/SYNTH/statements/income_statement"
    params = {"scope": "unconsolidated", "frequency": "quarterly"}
    assert client.get("/api/v1/companies/SYNTH/statements/notes", params=params).status_code == 422

    body = client.get(url, params=params).json()
    assert (body["title"], body["currency"]) == ("Income statement", "PKR")
    revenue = body["sections"][0]["lines"][0]
    assert revenue["label"] == "Revenue"
    verified, vendor, _ = revenue["cells"]
    assert verified["fact"]["external_checks"][0]["status"] == "agrees"
    assert verified["third_party"] is None
    assert (vendor["fact"], vendor["third_party"]["source"]) == (None, "tickeranalysts")

    runs = "/api/v1/companies/SYNTH/calculation-runs"
    run = client.post(runs, params={"scope": "unconsolidated"})
    assert run.status_code == 201
    table = client.get("/api/v1/companies/SYNTH/metric-table", params=params).json()
    assert table["latest_is_current"]
    assert table["columns"][0]["label"] == "FY2025 Q3"
    rows = {row["key"]: row for category in table["categories"] for row in category["rows"]}
    assert len(rows) == len(METRICS) + len(GROWTH)  # every metric, computed or not
    gross_margin = rows["gross_margin"]["cells"][0]
    assert (gross_margin["status"], gross_margin["value"]) == ("computed", "0.3750000000")
