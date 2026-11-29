"""Discounted cash flow and dividend discount models on in-memory inputs (synthetic values)."""

from datetime import date
from decimal import Decimal

import pytest

from finura.calculations.engine import FactSet, MetricStatus
from finura.financials.enums import PeriodType
from finura.valuation.intrinsic import (
    Assumptions,
    Model,
    ModelResult,
    Scenario,
    ScenarioAssumptions,
    model_fingerprint,
    present_values,
    value_models,
)
from tests.unit.test_calculations import fact, vendor
from tests.unit.test_valuation import FY2025, JUN_2026, PRICE

FY2024 = (PeriodType.ANNUAL, date(2024, 1, 1), date(2024, 12, 31))
BASE = ScenarioAssumptions(
    cost_of_equity=Decimal("0.10"),
    growth_rate=Decimal("0.05"),
    terminal_growth_rate=Decimal("0.02"),
    payout_ratio=Decimal("0.6"),
)
ASSUMPTIONS = Assumptions(forecast_years=2, scenarios={Scenario.BASE: BASE})
INPUTS = (
    fact("net_cash_from_operating_activities", "1000", FY2025),
    fact("capital_expenditure", "-400", FY2025),
    fact("share_capital", "100", JUN_2026),  # 10 shares at face value 10
    fact("eps_basic", "50", FY2025),
)


def run(
    *facts: object,
    third_party: tuple[object, ...] = (),
    assumptions: Assumptions = ASSUMPTIONS,
) -> dict[tuple[Model, Scenario], ModelResult]:
    found = value_models(
        FactSet(facts, third_party),  # type: ignore[arg-type]
        price=PRICE,
        face_value=Decimal(10),
        fiscal_year_end_month=12,
        assumptions=assumptions,
    )
    return {(r.model, r.scenario): r for r in found.results}


def test_two_stage_present_values() -> None:
    forecast, terminal = present_values(
        Decimal(600),
        years=2,
        cost_of_equity=Decimal("0.10"),
        growth_rate=Decimal("0.05"),
        terminal_growth_rate=Decimal("0.02"),
    )
    # 630 / 1.1 + 661.5 / 1.21; then 661.5 x 1.02 / 0.08 / 1.21
    assert round(forecast, 6) == Decimal("1119.421488")
    assert round(terminal, 6) == Decimal("6970.351240")


def test_terminal_growth_must_be_below_the_cost_of_equity() -> None:
    with pytest.raises(ValueError, match="above the terminal growth"):
        present_values(
            Decimal(1),
            years=1,
            cost_of_equity=Decimal("0.05"),
            growth_rate=Decimal(0),
            terminal_growth_rate=Decimal("0.05"),
        )


def test_dcf_values_the_last_fiscal_years_free_cash_flow_per_share() -> None:
    result = run(*INPUTS)[(Model.DCF, Scenario.BASE)]

    assert (result.status, result.provisional) == (MetricStatus.COMPUTED, False)
    assert result.value_per_share == Decimal("808.9772727273")  # 35,595 / 44
    assert result.difference_to_price == Decimal("0.6179545455")  # against a price of 500
    assert result.breakdown is not None
    assert result.breakdown.base == Decimal("600.0000000000")
    assert result.breakdown.equity_value == Decimal("8089.7727272727")
    assert {i.concept for i in result.inputs} == {
        "net_cash_from_operating_activities",
        "capital_expenditure",
        "share_capital",
    }


def test_ddm_grows_eps_times_payout() -> None:
    result = run(*INPUTS)[(Model.DDM, Scenario.BASE)]

    assert result.value_per_share == Decimal("404.4886363636")  # base 50 x 0.6 = 30
    assert result.breakdown is not None
    assert result.breakdown.base == Decimal("30.0000000000")
    assert result.breakdown.equity_value is None
    assert [i.concept for i in result.inputs] == ["eps_basic"]


def test_every_scenario_is_valued_in_order() -> None:
    bear = ScenarioAssumptions(Decimal("0.12"), Decimal("0.02"), Decimal("0.01"), Decimal("0.5"))
    bull = ScenarioAssumptions(Decimal("0.09"), Decimal("0.08"), Decimal("0.03"), Decimal("0.7"))
    assumptions = Assumptions(
        forecast_years=2,
        scenarios={Scenario.BULL: bull, Scenario.BASE: BASE, Scenario.BEAR: bear},
    )
    found = value_models(
        FactSet(INPUTS),
        price=PRICE,
        face_value=Decimal(10),
        fiscal_year_end_month=12,
        assumptions=assumptions,
    )
    dcf = [r for r in found.results if r.model is Model.DCF]
    assert [r.scenario for r in dcf] == [Scenario.BEAR, Scenario.BASE, Scenario.BULL]
    bear_value, base_value, bull_value = (r.value_per_share or Decimal(0) for r in dcf)
    assert 0 < bear_value < base_value < bull_value


def test_sensitivity_is_around_the_base_case() -> None:
    found = value_models(
        FactSet(INPUTS),
        price=PRICE,
        face_value=Decimal(10),
        fiscal_year_end_month=12,
        assumptions=ASSUMPTIONS,
    )
    table = next(s for s in found.sensitivities if s.model is Model.DCF)

    assert table.cost_of_equity == tuple(
        Decimal(r) for r in ("0.08", "0.09", "0.10", "0.11", "0.12")
    )
    assert table.terminal_growth_rate == tuple(
        Decimal(g) for g in ("0.010", "0.015", "0.020", "0.025", "0.030")
    )
    assert table.values[2][2] == Decimal("808.9772727273")  # the base case
    cheapest_rate_fastest_growth, dearest_rate_slowest_growth = (
        table.values[0][4],
        table.values[4][0],
    )
    assert cheapest_rate_fastest_growth is not None
    assert dearest_rate_slowest_growth is not None
    assert cheapest_rate_fastest_growth > dearest_rate_slowest_growth


def test_sensitivity_leaves_out_rates_not_above_terminal_growth() -> None:
    near = ScenarioAssumptions(Decimal("0.03"), Decimal(0), Decimal("0.02"), Decimal("0.5"))
    found = value_models(
        FactSet(INPUTS),
        price=PRICE,
        face_value=Decimal(10),
        fiscal_year_end_month=12,
        assumptions=Assumptions(forecast_years=1, scenarios={Scenario.BASE: near}),
    )
    table = found.sensitivities[0]
    # cost of equity 0.01 against terminal growth 0.01..0.03: none is meaningful
    assert table.values[0] == (None, None, None, None, None)
    assert table.values[2][2] is not None


def test_negative_free_cash_flow_blocks_the_dcf_in_every_scenario() -> None:
    found = run(
        fact("net_cash_from_operating_activities", "100", FY2025),
        fact("capital_expenditure", "-400", FY2025),
        fact("share_capital", "100", JUN_2026),
        fact("eps_basic", "50", FY2025),
    )
    dcf = found[(Model.DCF, Scenario.BASE)]
    assert (dcf.status, dcf.reason_code) == (MetricStatus.BLOCKED, "negative_base")
    assert found[(Model.DDM, Scenario.BASE)].status is MetricStatus.COMPUTED


def test_missing_inputs_block_with_the_reason() -> None:
    found = run(fact("share_capital", "100", JUN_2026))
    dcf = found[(Model.DCF, Scenario.BASE)]
    ddm = found[(Model.DDM, Scenario.BASE)]
    assert (dcf.reason_code, ddm.reason_code) == ("missing_input", "missing_input")
    assert "no fiscal year with net_cash_from_operating_activities" in (dcf.reason or "")
    assert "EPS" in (ddm.reason or "")


def test_a_loss_blocks_the_dividend_discount() -> None:
    found = run(*INPUTS[:3], fact("eps_basic", "-5", FY2025))
    assert found[(Model.DDM, Scenario.BASE)].reason_code == "negative_base"


def test_the_latest_fiscal_year_is_the_base() -> None:
    found = run(
        *INPUTS,
        fact("net_cash_from_operating_activities", "5000", FY2024),
        fact("capital_expenditure", "-1", FY2024),
    )
    result = found[(Model.DCF, Scenario.BASE)]
    assert result.breakdown is not None
    assert result.breakdown.base == Decimal("600.0000000000")


def test_an_older_year_never_stands_in_for_the_last_one() -> None:
    found = run(
        fact("net_cash_from_operating_activities", "1000", FY2025),  # no FY2025 capex
        fact("net_cash_from_operating_activities", "5000", FY2024),
        fact("capital_expenditure", "-1", FY2024),
        fact("share_capital", "100", JUN_2026),
    )
    result = found[(Model.DCF, Scenario.BASE)]
    assert (result.status, result.reason_code) == (MetricStatus.BLOCKED, "missing_input")
    assert (result.reason or "").startswith("the last fiscal year, to 2025-12-31:")


def test_third_party_cash_flow_makes_the_dcf_provisional() -> None:
    found = run(
        fact("share_capital", "100", JUN_2026),
        third_party=(
            vendor("net_cash_from_operating_activities", "1000", FY2025, precision="1"),
            vendor("capital_expenditure", "-400", FY2025, precision="1"),
        ),
    )
    result = found[(Model.DCF, Scenario.BASE)]
    assert (result.value_per_share, result.provisional) == (Decimal("808.9772727273"), True)


def test_fingerprint_changes_with_the_assumptions() -> None:
    facts = FactSet(list(INPUTS))
    first = model_fingerprint(facts, price=PRICE, face_value=Decimal(10), assumptions=ASSUMPTIONS)
    same = Assumptions(forecast_years=2, scenarios={Scenario.BASE: BASE})
    other = Assumptions(forecast_years=3, scenarios={Scenario.BASE: BASE})
    assert model_fingerprint(facts, price=PRICE, face_value=Decimal(10), assumptions=same) == first
    assert model_fingerprint(facts, price=PRICE, face_value=Decimal(10), assumptions=other) != first
