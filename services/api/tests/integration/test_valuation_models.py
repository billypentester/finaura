"""Valuation model runs on a SYNTHETIC report and a stored price (no live calls).

The synthetic report is one quarter, so both models block (no fiscal year);
the arithmetic is tested in tests/unit/test_valuation_models.py.
"""

from datetime import date
from typing import Any

import pytest
from fastapi.testclient import TestClient

from finura.valuation import service
from finura.valuation.schemas import ValuationModelRunCreate
from tests.integration.conftest import ACTOR, Pipeline
from tests.integration.test_valuation import (
    SCOPE,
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
