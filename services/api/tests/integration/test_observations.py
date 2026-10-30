"""Third-party observations and comparisons, with MOCKED sources and SYNTHETIC documents."""

from dataclasses import replace
from decimal import Decimal

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from finura.core.config import Settings
from finura.core.errors import DomainValidationError, PermissionDeniedError
from finura.financials.enums import PeriodType, StatementScope
from finura.ingestion.models import CandidateFact, IngestionJob
from finura.observations import service
from finura.observations.models import ExternalObservation
from finura.observations.types import CheckStatus
from finura.sources.models import AccessPolicy, Source
from tests.conftest import auth
from tests.fixtures.external_pages import ta_page
from tests.fixtures.pdf_builder import Page, Row
from tests.fixtures.synthetic_reports import PROFIT_OR_LOSS, consolidated, quarterly_report
from tests.integration.conftest import Pipeline

pytestmark = pytest.mark.integration


def _q3(**amounts: object) -> dict[str, object]:
    return {"company_id": "SYNTH", "fiscal_year": 2025, "fiscal_period": "Q3", **amounts}


# The unconsolidated SYNTH report, in rupees: revenue 40,000k for Q3 2025.
UNCONSOLIDATED_INCOME = _q3(
    revenue=40_000_000, gross_profit=15_000_000, profit_after_tax=8_000_000, taxation=-4_000_000
)


def _transport(html: str) -> httpx.MockTransport:
    return httpx.MockTransport(lambda _: httpx.Response(200, text=html))


def _refresh(session: Session, settings: Settings, html: str) -> service.RefreshSummary:
    return service.refresh_observations(
        session,
        "SYNTH",
        "tickeranalysts",
        settings=settings,
        actor="test",
        transport=_transport(html),
    )


@pytest.fixture
def report(pipeline: Pipeline) -> IngestionJob:
    # A consolidated profit or loss whose Q3 revenue (46,000k) differs from the unconsolidated one.
    rows = (
        Row("Turnover - net", ("46,000", "35,000", "120,000", "100,000"), note="5"),
        *PROFIT_OR_LOSS.rows[1:],
    )
    group = replace(consolidated(PROFIT_OR_LOSS), rows=rows)
    return pipeline.ingest(quarterly_report(extra_pages=(Page(statements=(group,)),)))


def _revenue(pipeline: Pipeline, job: IngestionJob, scope: StatementScope) -> CandidateFact:
    return pipeline.candidate(job, "revenue", PeriodType.QUARTER, statement_scope=scope)


def test_observations_are_stored_once_and_updated_on_change(pipeline: Pipeline) -> None:
    session, settings = pipeline.session, pipeline.settings
    page = ta_page(incomeStatements=[UNCONSOLIDATED_INCOME])
    first = _refresh(session, settings, page)
    assert (first.received, first.mapped, first.inserted) == (4, 4, 4)
    stored = session.scalars(select(ExternalObservation)).all()
    revenue = next(o for o in stored if o.concept == "revenue")
    assert (revenue.period_type, str(revenue.period_start), str(revenue.period_end)) == (
        PeriodType.QUARTER,
        "2025-07-01",
        "2025-09-30",
    )
    assert (revenue.fiscal_label, revenue.precision) == ("FY2025 Q3", Decimal(1_000_000))

    assert _refresh(session, settings, page).unchanged == 4
    changed = _refresh(
        session,
        settings,
        ta_page(incomeStatements=[{**UNCONSOLIDATED_INCOME, "revenue": 41_000_000}]),
    )
    assert (changed.updated, changed.unchanged) == (1, 3)


def test_an_item_reported_twice_with_different_values_is_not_stored(pipeline: Pipeline) -> None:
    year_end = {"company_id": "SYNTH", "fiscal_year": 2025}
    page = ta_page(
        balanceSheets=[
            {**year_end, "fiscal_period": "Q4", "total_assets": 250_000_000},
            {**year_end, "fiscal_period": "FY", "total_assets": 251_000_000},  # same date
        ]
    )
    summary = _refresh(pipeline.session, pipeline.settings, page)
    assert summary.inconsistent == ["balanceSheets.total_assets at 2025-12-31"]
    assert summary.inserted == 0


def test_only_permitted_known_sources_are_used(pipeline: Pipeline) -> None:
    session, settings = pipeline.session, pipeline.settings
    with pytest.raises(DomainValidationError, match="unknown source"):
        service.fetch("finhisaab", "SYNTH", settings)
    source = session.scalar(select(Source).where(Source.code == "tickeranalysts"))
    assert source is not None
    source.access_policy = AccessPolicy.RESTRICTED
    session.flush()
    with pytest.raises(PermissionDeniedError):
        _refresh(session, settings, ta_page(incomeStatements=[UNCONSOLIDATED_INCOME]))


def test_figures_agree_or_differ_once_the_source_scope_is_evident(
    pipeline: Pipeline, report: IngestionJob
) -> None:
    session = pipeline.session
    balance = _q3(total_assets=250_000_000, total_equity=131_000_000)
    _refresh(
        session,
        pipeline.settings,
        ta_page(incomeStatements=[UNCONSOLIDATED_INCOME], balanceSheets=[balance]),
    )

    revenue = _revenue(pipeline, report, StatementScope.UNCONSOLIDATED)
    equity = pipeline.candidate(report, "total_equity", PeriodType.INSTANT)
    other = _revenue(pipeline, report, StatementScope.CONSOLIDATED)
    checks = service.external_checks(session, revenue.company_id, [revenue, equity, other])

    (agrees,) = checks[revenue.id]
    assert (agrees.source, agrees.status, agrees.difference) == (
        "tickeranalysts",
        CheckStatus.AGREES,
        Decimal(0),
    )
    (differs,) = checks[equity.id]
    assert differs.status is CheckStatus.DIFFERS
    assert differs.difference == Decimal(-1_000_000)  # 130,000k against 131m
    assert differs.note is not None
    assert "non-controlling interest" in differs.note
    # Five figures agree with unconsolidated values, so the source is taken to be
    # unconsolidated and is not compared with consolidated ones.
    assert other.id not in checks


def test_without_evident_scope_a_match_in_the_other_scope_is_not_a_difference(
    pipeline: Pipeline, report: IngestionJob
) -> None:
    session = pipeline.session
    _refresh(session, pipeline.settings, ta_page(incomeStatements=[_q3(revenue=46_000_000)]))

    unconsolidated = _revenue(pipeline, report, StatementScope.UNCONSOLIDATED)
    consolidated_revenue = _revenue(pipeline, report, StatementScope.CONSOLIDATED)
    checks = service.external_checks(
        session, unconsolidated.company_id, [unconsolidated, consolidated_revenue]
    )
    assert [c.status for c in checks[unconsolidated.id]] == [CheckStatus.OTHER_SCOPE]
    assert [c.status for c in checks[consolidated_revenue.id]] == [CheckStatus.AGREES]


@pytest.fixture
def mocked_source(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    pages = {"html": ta_page(incomeStatements=[UNCONSOLIDATED_INCOME])}
    real = service.fetch

    def fetch(source: str, symbol: str, settings: Settings, transport: object = None) -> object:
        return real(source, symbol, settings, _transport(pages["html"]))

    monkeypatch.setattr(service, "fetch", fetch)
    return pages


def test_observations_api(
    client: TestClient, report: IngestionJob, mocked_source: dict[str, str]
) -> None:
    url = "/api/v1/companies/SYNTH/observations"
    params = {"source": "tickeranalysts"}
    assert client.post(f"{url}/refresh", params=params).status_code == 401
    assert client.post(f"{url}/refresh", params=params, headers=auth("reviewer")).status_code == 403
    assert (
        client.post(
            f"{url}/refresh", params={"source": "../x"}, headers=auth("ingestor")
        ).status_code
        == 422
    )

    refreshed = client.post(f"{url}/refresh", params=params, headers=auth("ingestor"))
    assert refreshed.status_code == 200
    assert refreshed.json()["inserted"] == 4

    listed = client.get(url, params={"concept": "revenue"}, headers=auth("reviewer")).json()
    assert [(i["source"], i["value"], i["fiscal_label"]) for i in listed["items"]] == [
        ("tickeranalysts", "40000000", "FY2025 Q3")
    ]

    candidates = client.get(
        f"/api/v1/ingestion-jobs/{report.id}/candidates",
        params={"concept": "revenue", "limit": 500},
        headers=auth("reviewer"),
    ).json()["items"]
    checked = {
        c["statement_scope"]: [x["status"] for x in c["external_checks"]]
        for c in candidates
        if c["period_type"] == "quarter" and c["period_end"] == "2025-09-30"
    }
    assert checked == {"unconsolidated": ["agrees"], "consolidated": []}
