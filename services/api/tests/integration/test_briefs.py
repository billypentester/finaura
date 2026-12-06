"""The company brief, on SYNTHETIC documents and a MOCKED source."""

from datetime import date
from decimal import Decimal
from typing import Any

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
from finura.chat.facts import fact_sheet
from finura.companies.models import Company
from finura.financials.enums import StatementScope, StatementType
from finura.financials.fiscal import Frequency
from finura.financials.statements import StatementKind
from finura.ingestion import review
from finura.ingestion.models import CandidateStatus
from finura.market.models import MarketPrice
from finura.valuation.fcf import BaseMethod
from finura.valuation.intrinsic import Model, Scenario
from finura.valuation.models import ValuationModelRun, ValuationRun
from tests.fixtures import vendor
from tests.fixtures.synthetic_reports import quarterly_report
from tests.fixtures.vendor import reported
from tests.integration.conftest import ACTOR, Pipeline
from tests.integration.test_valuation import _price

pytestmark = pytest.mark.integration

# A quarter the report does not cover, so the brief shows a third-party figure.
VENDOR_VALUES = [
    reported("revenue", 40_000_000),
    reported("revenue", 38_000_000, fiscal_period="Q2"),
]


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
    vendor.refresh(pipeline.session, pipeline.settings, VENDOR_VALUES, actor=ACTOR)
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
        ScopeBasis.LATEST_VERIFIED,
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
        vendor.SOURCE_CODE,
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


def _stored_input(concept: str, value: str, period_type: str, start: str | None, end: str) -> Any:
    """A model input exactly as runs have stored it (``calculations.service.input_json``)."""
    return {
        "concept": concept,
        "value": value,
        "period_type": period_type,
        "period_start": start,
        "period_end": end,
        "fact_ids": [],
        "document_ids": [],
        "pages": [],
        "derived_from": None,
        "observation_ids": ["00000000-0000-0000-0000-000000000001"],
        "third_party_sources": ["scstrade"],
    }


def _stored_model_result(model: Model, value: str, difference: str) -> Any:
    """A model-0.1.0 result as stored before the brief read its periods and breakdown."""
    dcf = model is Model.DCF
    inputs = (
        [
            _stored_input(
                "net_cash_from_operating_activities",
                "1500000000",
                "annual",
                "2024-01-01",
                "2024-12-31",
            ),
            _stored_input(
                "capital_expenditure", "-500000000", "annual", "2024-01-01", "2024-12-31"
            ),
            _stored_input("share_capital", "100000000", "instant", None, "2025-09-30"),
        ]
        if dcf
        else [
            _stored_input(
                "eps_trailing_twelve_months", "40.5", "annual", "2024-10-01", "2025-09-30"
            )
        ]
    )
    return {
        "model": model.value,
        "scenario": Scenario.BASE.value,
        "name": "Discounted cash flow (equity)" if dcf else "Dividend discount",
        "formula": "stored formula",
        "status": "computed",
        "period_type": "annual",
        "period_start": "2024-01-01" if dcf else "2024-10-01",
        "period_end": "2024-12-31" if dcf else "2025-09-30",
        "value_per_share": value,
        "difference_to_price": difference,
        "breakdown": {
            "base": "1000000000.0000000000" if dcf else "24.3000000000",
            "present_value_forecast": "600000000.0000000000" if dcf else "100.0000000000",
            "present_value_terminal": "900000000.0000000000" if dcf else "160.0000000000",
            "equity_value": "1500000000.0000000000" if dcf else None,
        },
        "reason_code": None,
        "reason": None,
        "provisional": True,
        "inputs": inputs,
    }


def test_brief_reads_stored_runs_with_their_periods_inputs_and_sensitivity(
    reviewed: Pipeline,
) -> None:
    """Runs stored before brief-0.5.0 are read unchanged; the brief adds what they hold."""
    session = reviewed.session
    company = session.scalar(select(Company).where(Company.symbol == "SYNTH"))
    assert company is not None
    _price(reviewed, date(2025, 11, 14), "260")
    price = session.scalar(select(MarketPrice).where(MarketPrice.company_id == company.id))
    assert price is not None
    stored = {
        "company_id": company.id,
        "statement_scope": StatementScope.UNCONSOLIDATED,
        "input_fingerprint": "f" * 64,
        "price_id": price.id,
        "price_date": price.trade_date,
        "price": price.price,
        "currency": "PKR",
        "price_source": "sarmaaya_price_history",
        "created_by": ACTOR,
    }
    session.add(
        ValuationRun(
            **stored,
            valuation_version="val-0.2.0",
            computed_count=1,
            blocked_count=0,
            provisional_count=1,
            results=[
                {
                    "key": "pe_trailing",
                    "name": "P/E (trailing twelve months)",
                    "unit": "times",
                    "formula": "price / EPS (last 12 months)",
                    "status": "computed",
                    "period_type": "annual",
                    "period_start": "2024-10-01",
                    "period_end": "2025-09-30",
                    "value": "6.4197530864",
                    "reason_code": None,
                    "reason": None,
                    "provisional": True,
                    "inputs": [],
                    "dividends": [],
                }
            ],
        )
    )
    base = {
        "cost_of_equity": "0.18",
        "growth_rate": "0.05",
        "terminal_growth_rate": "0.04",
        "payout_ratio": "0.6",
    }
    session.add(
        ValuationModelRun(
            **stored,
            model_version="model-0.1.0",
            assumptions={
                "forecast_years": 5,
                "scenarios": {"bear": None, "base": base, "bull": None},
            },
            note=None,
            computed_count=2,
            blocked_count=0,
            provisional_count=2,
            results=[
                _stored_model_result(Model.DCF, "150.0000000000", "-0.4230769231"),
                _stored_model_result(Model.DDM, "260.0000000000", "0.0000000000"),
            ],
            sensitivities=[
                {
                    "model": "dcf",
                    "cost_of_equity": ["0.17", "0.18", "0.19"],
                    "terminal_growth_rate": ["0.035", "0.040", "0.045"],
                    "values": [["160", "165", None], ["145", "150", "155"], ["135", "140", "144"]],
                }
            ],
        )
    )
    session.flush()

    brief = company_brief(session, company_symbol="SYNTH", scope=StatementScope.UNCONSOLIDATED)

    assert brief.valuation is not None
    (trailing,) = brief.valuation.items
    assert (trailing.period_end, trailing.period_label) == (
        date(2025, 9, 30),
        "12 months to 2025-09-30",
    )
    models = brief.valuation_models
    assert models is not None
    assert not models.latest_is_current  # its fingerprint is not today's inputs
    assert [(r.reason, r.models) for r in models.stale_reasons] == [
        ("inputs_changed", [Model.DCF, Model.DDM]),
        ("dcf_bases_not_recorded", [Model.DCF]),  # stored before the free cash flow bases
    ]
    # Stored before payouts were recorded: it reads, with nothing recorded.
    assert (models.assumptions.defaults_version, models.assumptions.payout_provenance) == (
        None,
        None,
    )
    dcf, ddm = models.items
    assert (dcf.period_label, ddm.period_label) == ("FY2024", "12 months to 2025-09-30")
    assert dcf.breakdown is not None
    assert dcf.breakdown.present_value_terminal == Decimal("900000000.0000000000")
    assert [(i.concept, i.unit, i.period_label) for i in dcf.inputs] == [
        ("net_cash_from_operating_activities", "monetary", "FY2024"),
        ("capital_expenditure", "monetary", "FY2024"),
        ("share_capital", "monetary", "at 2025-09-30"),
    ]
    assert [(i.concept, i.unit) for i in ddm.inputs] == [
        ("eps_trailing_twelve_months", "monetary_per_share")
    ]
    assert dcf.inputs[0].third_party_sources == ["scstrade"]
    (table,) = models.sensitivities
    assert table.values[0][2] is None
    assert CaveatCode.VALUATION_MODEL_RUN_OUT_OF_DATE in _codes(brief)
    assert any(
        c.message.startswith(
            "The latest discounted cash flow and dividend discount run is out of date "
            "(discounted cash flow (equity) and dividend discount: the price or inputs changed "
            "after this run; discounted cash flow (equity): made before the free cash flow bases"
        )
        for c in brief.caveats
    )
    assert dcf.base_method is BaseMethod.LAST_FISCAL_YEAR  # read as the only base it had
    assert (dcf.primary, dcf.fcf_base) == (True, None)

    sheet = fact_sheet(brief)
    assert "- P/E (trailing twelve months), 12 months to 2025-09-30: 6.42x [prov]" in sheet
    assert "- Base: free cash flow FY2024: PKR 1,000.0m [prov]" in sheet
    assert "- Inputs: trailing-twelve-month EPS 12 months to 2025-09-30: PKR 40.50 [3p]" in sheet
    assert "(terminal value 60.00% of the total)" in sheet
    assert "cost of equity 17.00% gives 165.00 and 19.00% gives 140.00" in sheet
    assert "- Base case: cost of equity 18.00%; growth 5.00% for 5 years" in sheet
