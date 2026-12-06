"""Market-based default assumptions, on in-memory dividend analyses (synthetic values)."""

from dataclasses import replace
from decimal import Decimal

import pytest

from finura.core.errors import DomainValidationError
from finura.dividends.analysis import DividendAnalysis, fiscal_year
from finura.valuation.defaults import (
    DEFAULTS_VERSION,
    EQUITY_RISK_PREMIUM,
    RISK_FREE_RATE,
    attribute,
    market_defaults,
    noted_defaults_version,
    payout_provenance,
)
from finura.valuation.intrinsic import (
    Assumptions,
    PayoutMethod,
    PayoutProvenance,
    Scenario,
    ScenarioAssumptions,
)
from tests.unit.test_calculations import vendor
from tests.unit.test_dividend_analysis import declared, eps, paid, run

# Final dividends in March, one per year: FY2022 to FY2025.
DIVIDENDS = [
    paid("2023-03-20", "4"),
    paid("2024-03-20", "6"),
    paid("2025-03-20", "9"),
    paid("2026-03-20", "12"),
]
DECLARED = [declared(2022, "40"), declared(2023, "60"), declared(2024, "90"), declared(2025, "120")]


def provenance(analysis: DividendAnalysis) -> PayoutProvenance | None:
    return payout_provenance(
        analysis, dividend_source="market_db", distribution_source="distributions"
    )


def required(analysis: DividendAnalysis) -> PayoutProvenance:
    found = provenance(analysis)
    assert found is not None
    return found


def test_payout_is_the_average_of_the_last_three_years_that_have_one() -> None:
    found = required(
        run(
            DIVIDENDS,
            DECLARED,
            eps(2022, "4"),  # 100%: older than the last three
            eps(2023, "20"),  # 30%
            eps(2024, "18"),  # 50%
            eps(2025, "30"),  # 40%
        )
    )
    assert found.payout_ratio == Decimal("0.4000")
    assert [y.fiscal_year for y in found.years] == ["FY2023", "FY2024", "FY2025"]
    assert not found.capped


def test_payout_above_earnings_is_capped_at_all_of_them() -> None:
    found = required(run(DIVIDENDS, DECLARED, eps(2025, "6")))  # 200%
    assert (found.payout_ratio, found.capped) == (Decimal(1), True)
    assert [y.fiscal_year for y in found.years] == ["FY2025"]


def test_without_any_payout_there_are_no_defaults() -> None:
    assert provenance(run(DIVIDENDS, DECLARED)) is None  # no EPS: no year has a payout
    with pytest.raises(DomainValidationError, match="Valuation tab"):
        market_defaults(None)


def test_missing_dividend_records_give_no_payout() -> None:
    # The source declares dividends but none are stored: no year matches.
    assert provenance(run([], DECLARED, eps(2024, "18"), eps(2025, "30"))) is None


def test_the_provenance_records_each_years_dividends_and_eps() -> None:
    analysis = run(DIVIDENDS, DECLARED, eps(2024, "18"), eps(2025, "30"))
    found = required(analysis)
    fy2025 = found.years[-1]
    matched = next(y for y in analysis.years if y.year.label == "FY2025")
    assert matched.eps is not None

    assert (found.method, found.defaults_version) == (
        PayoutMethod.AVERAGE_OF_MATCHED_YEARS,
        DEFAULTS_VERSION,
    )
    assert found.scenarios == tuple(Scenario)
    assert (fy2025.fiscal_year, fy2025.period_end) == ("FY2025", fiscal_year(2025, 12).end)
    assert (fy2025.payout_ratio, fy2025.dividend_per_share) == (Decimal("0.4"), Decimal(12))
    assert [(d.event_id, d.dividend_per_share) for d in fy2025.dividends] == [
        (DIVIDENDS[3].event_id, Decimal(12))
    ]
    assert (fy2025.eps, fy2025.eps_fact_ids) == (Decimal(30), matched.eps.fact_ids)
    assert fy2025.eps_third_party_sources == ()


def test_verified_eps_still_makes_the_payout_third_party() -> None:
    # Dividend records and distributions only come from third parties.
    found = required(run(DIVIDENDS, DECLARED, eps(2024, "18"), eps(2025, "30")))
    assert all(not y.eps_third_party_sources for y in found.years)
    assert found.third_party_sources == ("distributions", "market_db")
    assert found.third_party


def test_third_party_eps_is_named() -> None:
    period = fiscal_year(2025, 12).period
    vendor_eps = vendor("eps_basic", "30", period, source="vendor_b", precision="0.01")
    found = required(run(DIVIDENDS, DECLARED, third_party=(vendor_eps,)))
    assert found.years[0].eps_third_party_sources == ("vendor_b",)
    assert found.years[0].eps_observation_ids == (vendor_eps.observation_id,)
    assert found.third_party_sources == ("distributions", "market_db", "vendor_b")


def test_mixed_verified_and_third_party_eps() -> None:
    period = fiscal_year(2025, 12).period
    found = required(
        run(
            DIVIDENDS,
            DECLARED,
            eps(2024, "18"),
            third_party=(vendor("eps_basic", "30", period, precision="0.01"),),
        )
    )
    assert [(y.fiscal_year, y.eps_third_party_sources) for y in found.years] == [
        ("FY2024", ()),
        ("FY2025", ("vendor_a",)),
    ]
    assert found.third_party


def _defaults_assumptions(payout: str) -> Assumptions:
    request = market_defaults(required(run(DIVIDENDS, DECLARED, eps(2025, "30"))))
    entered = request.to_assumptions()
    return replace(
        entered,
        scenarios={
            s: replace(a, payout_ratio=Decimal(payout)) for s, a in entered.scenarios.items()
        },
    )


def test_attribute_records_the_defaults_rates_and_the_worked_out_payout() -> None:
    payout = required(run(DIVIDENDS, DECLARED, eps(2025, "30")))  # 40%
    found = attribute(_defaults_assumptions("0.40"), payout)

    assert found.defaults_version == DEFAULTS_VERSION
    assert found.payout_provenance == payout
    assert all(found.third_party_payout(s) for s in Scenario)


def test_attribute_leaves_the_owners_own_unattributed() -> None:
    payout = required(run(DIVIDENDS, DECLARED, eps(2025, "30")))
    owners = Assumptions(
        forecast_years=5,
        scenarios={
            Scenario.BASE: ScenarioAssumptions(
                cost_of_equity=Decimal("0.2"),
                growth_rate=Decimal("0.05"),
                terminal_growth_rate=Decimal("0.03"),
                payout_ratio=Decimal("0.5"),
            )
        },
    )
    found = attribute(owners, payout)
    assert (found.defaults_version, found.payout_provenance) == (None, None)
    assert not found.third_party_payout(Scenario.BASE)
    # The defaults' rates with the owner's payout: only the rates are the defaults'.
    found = attribute(_defaults_assumptions("0.55"), payout)
    assert (found.defaults_version, found.payout_provenance) == (DEFAULTS_VERSION, None)
    # Without a worked-out payout, any payout is the owner's.
    assert attribute(_defaults_assumptions("0.40"), None).payout_provenance is None


def test_attribute_names_the_cases_whose_payout_is_worked_out() -> None:
    payout = required(run(DIVIDENDS, DECLARED, eps(2025, "30")))
    entered = _defaults_assumptions("0.4")
    bull = replace(entered.scenarios[Scenario.BULL], payout_ratio=Decimal("0.6"))
    found = attribute(
        replace(entered, scenarios={**entered.scenarios, Scenario.BULL: bull}), payout
    )

    assert found.payout_provenance is not None
    assert found.payout_provenance.scenarios == (Scenario.BEAR, Scenario.BASE)
    assert [found.third_party_payout(s) for s in Scenario] == [True, True, False]


def test_the_version_a_note_names() -> None:
    request = market_defaults(required(run(DIVIDENDS, DECLARED, eps(2025, "30"))))
    assert noted_defaults_version(request.note) == DEFAULTS_VERSION
    assert noted_defaults_version("Market defaults market-2026-11-30: cost of equity") == (
        "market-2026-11-30"
    )
    assert noted_defaults_version("my own; not the Market defaults x: y") is None
    assert noted_defaults_version(None) is None


def test_the_defaults_and_their_note() -> None:
    request = market_defaults(required(run(DIVIDENDS, DECLARED, eps(2024, "18"), eps(2025, "30"))))
    base, bear, bull = request.scenarios.base, request.scenarios.bear, request.scenarios.bull
    assert bear is not None
    assert bull is not None
    assert request.forecast_years == 5
    assert base.cost_of_equity == RISK_FREE_RATE + EQUITY_RISK_PREMIUM == Decimal("0.1885")
    assert (bear.cost_of_equity, bull.cost_of_equity) == (Decimal("0.2085"), Decimal("0.1685"))
    assert [s.growth_rate for s in (bear, base, bull)] == [
        Decimal("0.04"),
        Decimal("0.08"),
        Decimal("0.12"),
    ]
    assert [s.terminal_growth_rate for s in (bear, base, bull)] == [
        Decimal("0.04"),
        Decimal("0.05"),
        Decimal("0.06"),
    ]
    assert {s.payout_ratio for s in (bear, base, bull)} == {Decimal("0.4500")}
    assert request.note is not None
    assert DEFAULTS_VERSION in request.note
    assert "the average of FY2024, FY2025" in request.note
    assert request.defaults_version == DEFAULTS_VERSION
    assert request.payout_provenance.payout_ratio == Decimal("0.4500")
    assert request.payout_provenance.third_party
    assert [y.fiscal_year for y in request.payout_provenance.years] == ["FY2024", "FY2025"]
    # The request is what the API returns and the web form posts back unchanged.
    assert request.to_assumptions().scenarios.keys() == {"bear", "base", "bull"}
