import pytest
from fastapi.testclient import TestClient

from finura.companies.reference_data import COMPANIES

pytestmark = pytest.mark.integration


def test_liveness(client: TestClient) -> None:
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.headers["X-Request-ID"]


def test_readiness_checks_database(client: TestClient) -> None:
    response = client.get("/api/v1/health/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}


def test_get_company_by_symbol_is_case_insensitive(client: TestClient) -> None:
    response = client.get("/api/v1/companies/ffc")
    assert response.status_code == 200
    body = response.json()
    assert body["symbol"] == "FFC"
    assert body["name"] == "Fauji Fertilizer Company Limited"
    assert body["sector"] == {"code": "FERTILIZER", "name": "Fertilizer"}
    assert body["identity_status"] == "verified"
    assert body["identity_source_url"] == "https://dps.psx.com.pk/company/FFC"


def test_unknown_company_returns_structured_404(client: TestClient) -> None:
    response = client.get("/api/v1/companies/NOPE")
    assert response.status_code == 404
    error = response.json()["error"]
    assert error["code"] == "not_found"
    assert error["request_id"] == response.headers["X-Request-ID"]


def test_list_companies_paginates(client: TestClient) -> None:
    response = client.get("/api/v1/companies", params={"limit": 1, "offset": 1})
    body = response.json()
    assert body["total"] == len(COMPANIES)
    assert [c["symbol"] for c in body["items"]] == ["FFC"]


def test_search_matches_aliases(client: TestClient) -> None:
    response = client.get("/api/v1/companies", params={"q": "engro"})
    assert [c["symbol"] for c in response.json()["items"]] == ["EFERT"]


def test_search_escapes_like_wildcards(client: TestClient) -> None:
    response = client.get("/api/v1/companies", params={"q": "%"})
    assert response.json()["total"] == 0


@pytest.mark.parametrize(
    ("query", "match_type"),
    [
        ("FFC", "symbol"),
        ("  ffc ", "symbol"),
        ("Fauji Fertilizer Company", "alias"),
        ("fauji fertilizer company limited", "alias"),
    ],
)
def test_resolve_exact_matches(client: TestClient, query: str, match_type: str) -> None:
    body = client.get("/api/v1/companies/resolve", params={"query": query}).json()
    assert body["status"] == "resolved"
    assert body["match_type"] == match_type
    assert body["company"]["symbol"] == "FFC"


def test_resolve_partial_match_returns_candidates_not_a_guess(client: TestClient) -> None:
    body = client.get("/api/v1/companies/resolve", params={"query": "fertilizer"}).json()
    assert body["status"] == "candidates"
    assert body["company"] is None
    assert sorted(c["symbol"] for c in body["candidates"]) == ["EFERT", "FFC"]


def test_resolve_unknown_returns_not_found(client: TestClient) -> None:
    body = client.get("/api/v1/companies/resolve", params={"query": "XYZQ"}).json()
    assert body["status"] == "not_found"
    assert body["candidates"] == []


def test_invalid_query_parameters_use_the_standard_error_shape(client: TestClient) -> None:
    response = client.get("/api/v1/companies", params={"limit": 0})
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "invalid_request"
    assert "query.limit" in error["message"]
    assert client.get("/api/v1/companies/resolve", params={"query": ""}).status_code == 422


def test_unknown_route_uses_the_standard_error_shape(client: TestClient) -> None:
    response = client.get("/api/v1/does-not-exist")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


@pytest.mark.parametrize("origin", ["http://localhost:3000", "http://127.0.0.1:3000"])
def test_local_web_app_origins_are_allowed(client: TestClient, origin: str) -> None:
    # Browsers treat localhost and 127.0.0.1 as different origins.
    response = client.get("/api/v1/health", headers={"Origin": origin})
    assert response.headers["access-control-allow-origin"] == origin


def test_foreign_origins_are_not_allowed(client: TestClient) -> None:
    response = client.get("/api/v1/health", headers={"Origin": "http://evil.example"})
    assert "access-control-allow-origin" not in response.headers
