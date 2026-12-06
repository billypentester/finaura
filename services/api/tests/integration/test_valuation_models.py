"""Valuation model runs on a SYNTHETIC report and a stored price (no live calls).

The synthetic report is one quarter, so both models block (no fiscal year);
the arithmetic is tested in tests/unit/test_valuation_models.py.
"""

import copy
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from finura.dividends import service as dividends
from finura.dividends.models import DividendEvent
from finura.financials.enums import FactUnit, PeriodType
from finura.observations.models import ExternalObservation
from finura.sources import scstrade
from finura.sources.models import Source
from finura.valuation import defaults, intrinsic, service
from finura.valuation.models import ValuationModelRun
from finura.valuation.schemas import (
    ModelAssumptions,
    ValuationModelRunCreate,
    ValuationModelRunRead,
)
from tests.fixtures import vendor as fake_vendor
from tests.integration.conftest import ACTOR, Pipeline
from tests.integration.test_valuation import (
    SCOPE,
    _company,
    _price,
    report,  # noqa: F401 - the fixture
)

pytestmark = pytest.mark.integration

URL = "/api/v1/companies/SYNTH/valuation-model-runs"
BASE = {
    "cost_of_equity": "0.18",
    "growth_rate": "0.05",
    "terminal_growth_rate": "0.04",
    "payout_ratio": "0.7",
}


def _request(note: str | None = None, **base: str) -> dict[str, Any]:
    return {"forecast_years": 5, "scenarios": {"base": {**BASE, **base}}, "note": note}


@pytest.mark.usefixtures("report")
def test_a_model_run_stores_the_assumptions_and_blocks_without_a_fiscal_year(
    pipeline: Pipeline,
) -> None:
    _price(pipeline, date(2025, 11, 14), "260")
    request = ValuationModelRunCreate.model_validate(_request(note="first try"))
    run, created = service.run_valuation_models(
        pipeline.session, company_symbol="SYNTH", scope=SCOPE, request=request, actor=ACTOR
    )

    assert created
    assert run.assumptions == {
        "forecast_years": 5,
        "scenarios": {"bear": None, "base": BASE, "bull": None},
        "defaults_version": None,  # the owner's own rates
        "payout_provenance": {"method": "entered"},  # no payout can be worked out for SYNTH
    }
    assert run.note == "first try"
    assert {(r["model"], r["scenario"], r["status"]) for r in run.results} == {
        ("dcf", "base", "blocked"),
        ("ddm", "base", "blocked"),
    }
    assert run.sensitivities == []
    assert (run.computed_count, run.blocked_count) == (0, 2)

    # The same assumptions (written differently, with another note) return the stored run.
    same = ValuationModelRunCreate.model_validate(_request(note="again", cost_of_equity="0.180"))
    again, created = service.run_valuation_models(
        pipeline.session, company_symbol="SYNTH", scope=SCOPE, request=same, actor=ACTOR
    )
    assert (again.id, created, again.note) == (run.id, False, "first try")
    status = service.valuation_model_status(pipeline.session, company_symbol="SYNTH", scope=SCOPE)
    assert (status.latest_run, status.latest_is_current) == (run, True)

    _price(pipeline, date(2025, 11, 17), "270")
    assert not service.valuation_model_status(
        pipeline.session, company_symbol="SYNTH", scope=SCOPE
    ).latest_is_current


@pytest.mark.usefixtures("report")
def test_valuation_models_api(client: TestClient, pipeline: Pipeline) -> None:
    params = {"scope": SCOPE.value}
    assert client.get(f"{URL}/latest", params=params).json() == {
        "latest_run": None,
        "latest_is_current": False,
        "stale_reasons": [],
        "defaults_version": defaults.DEFAULTS_VERSION,
    }
    missing = client.post(URL, params=params, json=_request())
    assert missing.status_code == 422
    assert "no final share price" in missing.json()["error"]["message"]

    _price(pipeline, date(2025, 11, 14), "260")
    created = client.post(URL, params=params, json=_request())
    assert created.status_code == 201
    body = created.json()
    assert body["model_version"].startswith("model-")
    assert body["assumptions"]["scenarios"]["base"]["cost_of_equity"] == "0.18"
    assert body["results"][0]["reason_code"] == "missing_input"
    assert client.post(URL, params=params, json=_request()).status_code == 200

    latest = client.get(f"{URL}/latest", params=params).json()
    assert (latest["latest_run"]["id"], latest["latest_is_current"]) == (body["id"], True)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"cost_of_equity": 0.18}, "not float"),
        ({"terminal_growth_rate": "0.18"}, "below the cost of equity"),
        ({"cost_of_equity": "0"}, "greater than 0"),
        ({"payout_ratio": "0"}, "greater than 0"),
    ],
)
@pytest.mark.usefixtures("report")
def test_invalid_assumptions_are_refused(
    client: TestClient, pipeline: Pipeline, change: dict[str, Any], message: str
) -> None:
    _price(pipeline, date(2025, 11, 14), "260")
    body = _request()
    body["scenarios"]["base"].update(change)
    response = client.post(URL, params={"scope": SCOPE.value}, json=body)
    assert response.status_code == 422
    assert message in response.text


@pytest.mark.usefixtures("report")
def test_assumptions_need_a_base_case_and_known_fields(
    client: TestClient, pipeline: Pipeline
) -> None:
    _price(pipeline, date(2025, 11, 14), "260")
    no_base = {"forecast_years": 5, "scenarios": {"bull": BASE}}
    assert client.post(URL, params={"scope": SCOPE.value}, json=no_base).status_code == 422
    extra = {**_request(), "discount_rate": "0.2"}
    assert client.post(URL, params={"scope": SCOPE.value}, json=extra).status_code == 422
    years = {**_request(), "forecast_years": 0}
    assert client.post(URL, params={"scope": SCOPE.value}, json=years).status_code == 422


def test_scope_is_required(client: TestClient) -> None:
    assert client.post(URL, json=_request()).status_code == 422


# A payout worked out for SYNTH (December year end): FY2024's interim and final add
# up to the distributions source's 200% of a face value of 10, over an EPS of 40.
RETRIEVED = datetime(2025, 11, 15, tzinfo=UTC)
VENDOR_VALUES = [
    # Agrees with the report's Q3 2025 figures, so the vendor is evidently in its scope.
    fake_vendor.reported("revenue", 40_000_000),
    fake_vendor.reported("profit_after_tax", 8_000_000),
    fake_vendor.reported(
        "eps_basic", 40, fiscal_year=2024, fiscal_period="FY", precision=Decimal("0.01")
    ),
]


def _dividend(pipeline: Pipeline, reference: str, ex_date: date, dps: str) -> DividendEvent:
    source = dividends.dividend_source(pipeline.session)
    event = DividendEvent(
        company_id=_company(pipeline).id,
        source_id=source.id,
        source_reference=reference,
        ex_date=ex_date,
        dividend_per_share=Decimal(dps),
        face_value=Decimal(10),
        payout_percent=Decimal(dps) * 10,
        currency="PKR",
        source_updated_at=RETRIEVED,
        retrieved_at=RETRIEVED,
        raw={},
    )
    pipeline.session.add(event)
    pipeline.session.flush()
    return event


def _distribution(pipeline: Pipeline, fiscal_year: int, percent: str) -> ExternalObservation:
    source = pipeline.session.scalar(select(Source).where(Source.code == scstrade.SOURCE_CODE))
    assert source is not None
    observation = ExternalObservation(
        company_id=_company(pipeline).id,
        source_id=source.id,
        source_field="distribution.cash_dividend",
        source_label="cash_dividend",
        concept=None,
        statement_scope=None,
        period_type=PeriodType.ANNUAL,
        period_start=date(fiscal_year, 1, 1),
        period_end=date(fiscal_year, 12, 31),
        fiscal_label=f"FY{fiscal_year}",
        value=Decimal(percent),
        unit=FactUnit.PERCENT,
        currency=None,
        precision=Decimal("0.01"),
        source_url="https://scstrade.example/SYNTH",
        retrieved_at=RETRIEVED,
        raw={},
    )
    pipeline.session.add(observation)
    pipeline.session.flush()
    return observation


@pytest.fixture
def payout(request: pytest.FixtureRequest, pipeline: Pipeline) -> tuple[DividendEvent, ...]:
    """SYNTH's FY2024 dividends (a 50% payout), a third-party EPS and a price."""
    request.getfixturevalue("report")
    fake_vendor.refresh(pipeline.session, pipeline.settings, VENDOR_VALUES, actor=ACTOR)
    events = (
        _dividend(pipeline, "i1", date(2024, 8, 8), "8"),
        _dividend(pipeline, "f1", date(2025, 3, 6), "12"),
    )
    _distribution(pipeline, 2024, "200")
    _price(pipeline, date(2025, 11, 14), "260")
    return events


def _defaults_run(pipeline: Pipeline) -> ValuationModelRun:
    request = service.market_default_assumptions(
        pipeline.session, company_symbol="SYNTH", scope=SCOPE
    )
    run, _ = service.run_valuation_models(
        pipeline.session, company_symbol="SYNTH", scope=SCOPE, request=request, actor=ACTOR
    )
    return run


def _status(pipeline: Pipeline) -> service.ValuationModelStatus:
    return service.valuation_model_status(pipeline.session, company_symbol="SYNTH", scope=SCOPE)


def _reasons(pipeline: Pipeline) -> list[tuple[str, list[str]]]:
    return [(s.reason.value, [m.value for m in s.models]) for s in _status(pipeline).stale_reasons]


def test_a_defaults_run_records_the_defaults_and_where_its_payout_came_from(
    pipeline: Pipeline, payout: tuple[DividendEvent, ...]
) -> None:
    run = _defaults_run(pipeline)

    assert run.assumptions["defaults_version"] == defaults.DEFAULTS_VERSION
    provenance = run.assumptions["payout_provenance"]
    assert provenance["method"] == "average_of_matched_years"
    assert (provenance["payout_ratio"], provenance["defaults_version"]) == (
        "0.5000",
        defaults.DEFAULTS_VERSION,
    )
    assert provenance["scenarios"] == ["bear", "base", "bull"]
    (year,) = provenance["years"]
    assert (year["fiscal_year"], year["eps"], year["eps_fact_ids"]) == ("FY2024", "40", [])
    assert [d["event_id"] for d in year["dividends"]] == [str(e.id) for e in payout]
    assert year["eps_third_party_sources"] == [fake_vendor.SOURCE_CODE]
    assert provenance["third_party"] is True
    assert provenance["third_party_sources"] == sorted(
        [dividends.SOURCE_CODE, scstrade.SOURCE_CODE, fake_vendor.SOURCE_CODE]
    )
    assert ValuationModelRunRead.model_validate(run).assumptions.payout_provenance is not None
    status = _status(pipeline)
    assert (status.latest_run, status.latest_is_current, status.stale_reasons) == (run, True, ())

    # The same defaults again return the stored run.
    assert _defaults_run(pipeline).id == run.id


def test_the_defaults_api_shows_the_version_and_the_payout_records(
    client: TestClient,
    pipeline: Pipeline,
    payout: tuple[DividendEvent, ...],
) -> None:
    params = {"scope": SCOPE.value}
    body = client.get(f"{URL}/defaults", params=params).json()
    assert body["defaults_version"] == defaults.DEFAULTS_VERSION
    assert body["payout_provenance"]["years"][0]["fiscal_year"] == "FY2024"
    assert body["scenarios"]["base"]["payout_ratio"] == "0.5000"

    # Posted back as the web form does (numbers only), it is still recorded as the defaults'.
    posted = {k: body[k] for k in ("forecast_years", "scenarios", "note")}
    created = client.post(URL, params=params, json=posted)
    assert created.status_code == 201
    assumptions = created.json()["assumptions"]
    assert assumptions["defaults_version"] == defaults.DEFAULTS_VERSION
    assert assumptions["payout_provenance"]["payout_ratio"] == "0.5000"
    latest = client.get(f"{URL}/latest", params=params).json()
    assert (latest["latest_is_current"], latest["stale_reasons"]) == (True, [])
    # The full defaults response is refused as a request: provenance is never taken from it.
    assert client.post(URL, params=params, json=body).status_code == 422


def test_a_dividend_change_makes_only_the_dividend_discount_out_of_date(
    pipeline: Pipeline,
    payout: tuple[DividendEvent, ...],
) -> None:
    run = _defaults_run(pipeline)
    distribution = pipeline.session.scalar(
        select(ExternalObservation).where(
            ExternalObservation.source_field == "distribution.cash_dividend"
        )
    )
    assert distribution is not None
    stored = copy.deepcopy((run.assumptions, run.results, run.input_fingerprint))

    # Another FY2024 interim, and the source's total corrected to match: payout 62.5%.
    _dividend(pipeline, "i2", date(2024, 11, 3), "5")
    distribution.value = Decimal(250)
    pipeline.session.flush()

    assert _reasons(pipeline) == [("payout_changed", ["ddm"])]
    (reason,) = _status(pipeline).stale_reasons
    assert reason.message == "the dividends or EPS behind its 50.00% payout changed (now 62.50%)"
    pipeline.session.refresh(run)
    assert (run.assumptions, run.results, run.input_fingerprint) == stored  # never rewritten

    # Running the defaults again stores a new run; the old one stays as it was.
    again = _defaults_run(pipeline)
    assert again.id != run.id
    assert again.assumptions["payout_provenance"]["payout_ratio"] == "0.6250"
    assert pipeline.session.get(ValuationModelRun, run.id) is run


def test_dividends_no_longer_matching_make_the_dividend_discount_out_of_date(
    pipeline: Pipeline,
    payout: tuple[DividendEvent, ...],
) -> None:
    _defaults_run(pipeline)
    _dividend(pipeline, "i2", date(2024, 11, 3), "5")  # no longer adds up to the 200%
    assert _reasons(pipeline) == [("payout_changed", ["ddm"])]
    assert "no payout can be worked out" in _status(pipeline).stale_reasons[0].message


def test_the_owners_payout_is_not_affected_by_dividend_changes(
    pipeline: Pipeline,
    payout: tuple[DividendEvent, ...],
) -> None:
    request = ValuationModelRunCreate.model_validate(_request())  # payout 70%, own rates
    run, _ = service.run_valuation_models(
        pipeline.session, company_symbol="SYNTH", scope=SCOPE, request=request, actor=ACTOR
    )
    assert (run.assumptions["defaults_version"], run.assumptions["payout_provenance"]) == (
        None,
        {"method": "entered"},
    )
    _dividend(pipeline, "i2", date(2024, 11, 3), "5")
    assert _status(pipeline).latest_is_current


def test_new_defaults_make_runs_made_with_them_out_of_date(
    pipeline: Pipeline,
    payout: tuple[DividendEvent, ...],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run = _defaults_run(pipeline)
    monkeypatch.setattr(defaults, "DEFAULTS_VERSION", "market-next")

    status = _status(pipeline)
    assert not status.latest_is_current
    assert status.defaults_version == "market-next"
    assert _reasons(pipeline) == [("defaults_version", ["dcf", "ddm"])]
    assert status.stale_reasons[0].message == (
        f"made with the market defaults {run.assumptions['defaults_version']}; "
        "they are now market-next"
    )
    # The same rates under the new version are a new run (a different fingerprint).
    again = _defaults_run(pipeline)
    assert again.id != run.id
    assert again.assumptions["defaults_version"] == "market-next"
    assert _status(pipeline).latest_is_current


def test_new_defaults_leave_the_owners_own_rates_current(
    pipeline: Pipeline,
    payout: tuple[DividendEvent, ...],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Own rates with the worked-out payout: only the dividend discount used the defaults."""
    request = ValuationModelRunCreate.model_validate(_request(payout_ratio="0.5"))
    service.run_valuation_models(
        pipeline.session, company_symbol="SYNTH", scope=SCOPE, request=request, actor=ACTOR
    )
    assert _status(pipeline).latest_is_current
    monkeypatch.setattr(defaults, "DEFAULTS_VERSION", "market-next")
    assert _reasons(pipeline) == [("defaults_version", ["ddm"])]


def _legacy_run(pipeline: Pipeline, note: str, **base: str) -> ValuationModelRun:
    """A model-0.1.0 run as stored before provenance: assumptions as entered, no more."""
    company = _company(pipeline)
    inputs = service.valuation_inputs(pipeline.session, company, SCOPE)
    entered = {**BASE, **base}
    assumptions = {
        "forecast_years": 5,
        "scenarios": {"bear": None, "base": entered, "bull": None},
    }
    run = ValuationModelRun(
        company_id=company.id,
        statement_scope=SCOPE,
        model_version="model-0.1.0",
        # The fingerprint as model-0.1.0 worked it out (unchanged for these assumptions).
        input_fingerprint=intrinsic.model_fingerprint(
            inputs.facts,
            price=inputs.price,
            face_value=inputs.face_value,
            assumptions=ModelAssumptions.model_validate(assumptions).to_assumptions(),
        ),
        price_id=inputs.price.price_id,
        price_date=inputs.price.trade_date,
        price=inputs.price.price,
        currency=inputs.price.currency,
        price_source=inputs.price.source,
        assumptions=assumptions,
        note=note,
        computed_count=0,
        blocked_count=2,
        provisional_count=0,
        created_by=ACTOR,
        results=[],
        sensitivities=[],
    )
    pipeline.session.add(run)
    pipeline.session.flush()
    return run


def test_runs_stored_before_provenance_still_read_and_keep_their_fingerprint(
    pipeline: Pipeline,
    payout: tuple[DividendEvent, ...],
) -> None:
    run = _legacy_run(pipeline, note="my own view")
    stored = copy.deepcopy((run.assumptions, run.input_fingerprint))

    read = ValuationModelRunRead.model_validate(run)
    assert (read.assumptions.defaults_version, read.assumptions.payout_provenance) == (None, None)
    assert _status(pipeline).latest_is_current  # the owner's own: unchanged inputs, current
    # The same assumptions posted now return that run: its fingerprint still matches.
    request = ValuationModelRunCreate.model_validate(_request())
    again, created = service.run_valuation_models(
        pipeline.session, company_symbol="SYNTH", scope=SCOPE, request=request, actor=ACTOR
    )
    assert (again.id, created) == (run.id, False)
    pipeline.session.refresh(run)
    assert (run.assumptions, run.input_fingerprint) == stored


def test_defaults_runs_stored_before_provenance_say_what_is_unknown(
    pipeline: Pipeline,
    payout: tuple[DividendEvent, ...],
) -> None:
    _legacy_run(pipeline, note=f"Market defaults {defaults.DEFAULTS_VERSION}: cost of equity")
    assert _reasons(pipeline) == [("payout_not_recorded", ["ddm"])]

    _legacy_run(
        pipeline,
        note="Market defaults market-2026-11-30: cost of equity 18.63%",
        cost_of_equity="0.1863",
    )
    assert _reasons(pipeline) == [
        ("defaults_version", ["dcf", "ddm"]),
        ("payout_not_recorded", ["ddm"]),
    ]
