"""The company brief, on SYNTHETIC documents and a MOCKED source."""

from decimal import Decimal

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from finura.briefs.schemas import (
    BriefLine,
    BriefStatement,
    CaveatCode,
    CompanyBriefRead,
    ScopeBasis,
    ValueBasis,
)
from finura.briefs.service import BRIEF_VERSION, company_brief
from finura.calculations import service as calculations
from finura.companies.models import Company
from finura.financials.enums import StatementScope, StatementType
from finura.financials.fiscal import Frequency
from finura.financials.statements import StatementKind
from finura.ingestion import review
from finura.ingestion.models import CandidateStatus
from finura.observations import service as observations
from tests.fixtures.external_pages import ta_page
from tests.fixtures.synthetic_reports import quarterly_report
from tests.integration.conftest import ACTOR, Pipeline

pytestmark = pytest.mark.integration

# A quarter the report does not cover, so the brief shows a third-party figure.
VENDOR_PAGE = ta_page(
    incomeStatements=[
        {"company_id": "SYNTH", "fiscal_year": 2025, "fiscal_period": "Q3", "revenue": 40_000_000},
        {"company_id": "SYNTH", "fiscal_year": 2025, "fiscal_period": "Q2", "revenue": 38_000_000},
    ]
)


@pytest.fixture
def reviewed(pipeline: Pipeline) -> Pipeline:
    job = pipeline.ingest(quarterly_report())
    for candidate in pipeline.candidates(job, status=CandidateStatus.PENDING_REVIEW):
        if candidate.statement_type in (
            StatementType.PROFIT_OR_LOSS,
            StatementType.FINANCIAL_POSITION,
            StatementType.CASH_FLOWS,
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
    return pipeline


def _statement(
    brief: CompanyBriefRead, kind: StatementKind, frequency: Frequency
) -> BriefStatement:
    (found,) = [s for s in brief.statements if s.statement is kind and s.frequency is frequency]
    return found


def _line(statement: BriefStatement, key: str) -> BriefLine:
    (found,) = [line for line in statement.lines if line.key == key]
    return found


def _codes(brief: CompanyBriefRead) -> set[CaveatCode]:
    return {caveat.code for caveat in brief.caveats}


def test_brief_cites_facts_and_third_party_figures(reviewed: Pipeline) -> None:
    brief = company_brief(reviewed.session, company_symbol="synth", scope=None)

    assert brief.brief_version == BRIEF_VERSION
    assert (brief.statement_scope, brief.scope_basis) == (
        StatementScope.UNCONSOLIDATED,
        ScopeBasis.MORE_VERIFIED_FACTS,
    )
    assert brief.coverage.verified_facts > 0
    assert len(brief.statements) == 6  # three statements, annual and quarterly

    income = _statement(brief, StatementKind.INCOME_STATEMENT, Frequency.QUARTERLY)
    assert [c.label for c in income.columns][:2] == ["FY2025 Q3", "FY2025 Q2"]
    q3, q2, *_ = _line(income, "revenue").values
    assert q3 is not None
    assert q3.basis is ValueBasis.VERIFIED
    assert q3.fact_id is not None
    assert q3.document_id is not None
    assert q2 is not None
    assert (q2.basis, q2.value, q2.source) == (
        ValueBasis.THIRD_PARTY,
        Decimal(38_000_000),
        "tickeranalysts",
    )
    # A fertilizer company does not show exploration and production lines.
    assert "royalty" not in {line.key for line in income.lines}

    assert brief.metrics is None
    assert brief.valuation is None
    assert brief.valuation_models is None
    assert brief.price is None
    # SYNTH has no face value recorded, so no dividend analysis.
    assert brief.dividend_analysis is None
    assert {
        CaveatCode.THIRD_PARTY_FIGURES,
        CaveatCode.NO_CALCULATION_RUN,
        CaveatCode.NO_PRICE,
        CaveatCode.NO_VALUATION_RUN,
        CaveatCode.NO_VALUATION_MODEL_RUN,
    } <= _codes(brief)
    assert CaveatCode.NO_VERIFIED_FACTS not in _codes(brief)


def test_brief_reads_the_latest_metric_run_without_recalculating(reviewed: Pipeline) -> None:
    session = reviewed.session
    calculations.run_calculations(
        session, company_symbol="SYNTH", scope=StatementScope.UNCONSOLIDATED, actor=ACTOR
    )

    brief = company_brief(session, company_symbol="SYNTH", scope=None)

    assert brief.metrics is not None
    assert brief.metrics.latest_is_current
    assert brief.metrics.items
    keys = [item.key for item in brief.metrics.items]
    assert len(keys) == len(set(keys))  # one latest value per metric
    gross_margin = next(item for item in brief.metrics.items if item.key == "gross_margin")
    assert gross_margin.period_label == "FY2025 Q3"
    assert not gross_margin.provisional
    assert CaveatCode.NO_CALCULATION_RUN not in _codes(brief)


def test_requested_scope_without_facts(reviewed: Pipeline) -> None:
    brief = company_brief(
        reviewed.session, company_symbol="SYNTH", scope=StatementScope.CONSOLIDATED
    )

    assert brief.scope_basis is ScopeBasis.REQUESTED
    assert brief.coverage.verified_facts == 0
    assert {CaveatCode.NO_VERIFIED_FACTS, CaveatCode.STATEMENT_WITHOUT_FIGURES} <= _codes(brief)


def test_exploration_company_shows_exploration_lines(reviewed: Pipeline) -> None:
    session = reviewed.session
    company = session.scalar(select(Company).where(Company.symbol == "SYNTH"))
    assert company is not None
    company.sector_code = "OIL_GAS_EXPLORATION"
    session.flush()
    session.expire(company)

    brief = company_brief(session, company_symbol="SYNTH", scope=None)

    income = _statement(brief, StatementKind.INCOME_STATEMENT, Frequency.ANNUAL)
    keys = [line.key for line in income.lines]
    assert keys.index("revenue") < keys.index("royalty") < keys.index("gross_profit")
    assert "exploration_expenditure" in keys
    balance = _statement(brief, StatementKind.BALANCE_SHEET, Frequency.ANNUAL)
    assert "development_and_production_assets" in {line.key for line in balance.lines}
    assert brief.company.sector_code == "OIL_GAS_EXPLORATION"


def test_brief_api(client: TestClient, reviewed: Pipeline) -> None:
    body = client.get("/api/v1/companies/SYNTH/brief").json()
    assert body["brief_version"] == BRIEF_VERSION
    assert body["statement_scope"] == "unconsolidated"
    assert body["disclaimer"]

    requested = client.get("/api/v1/companies/SYNTH/brief", params={"scope": "consolidated"})
    assert requested.json()["scope_basis"] == "requested"
    assert client.get("/api/v1/companies/NOPE/brief").status_code == 404
    assert client.get("/api/v1/companies/SYNTH/brief", params={"scope": "x"}).status_code == 422
