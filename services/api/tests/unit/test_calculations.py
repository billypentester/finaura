"""The calculation engine on in-memory facts (synthetic values)."""

import uuid
from datetime import date
from decimal import Decimal

import pytest

from finura.calculations.definitions import METRICS, MetricUnit
from finura.calculations.engine import (
    FactInput,
    FactSet,
    MetricResult,
    MetricStatus,
    ThirdPartyInput,
    calculate,
    input_fingerprint,
)
from finura.financials.enums import PeriodType

Q1_2026 = (PeriodType.QUARTER, date(2026, 1, 1), date(2026, 3, 31))
Q1_2025 = (PeriodType.QUARTER, date(2025, 1, 1), date(2025, 3, 31))
Q4_2025 = (PeriodType.QUARTER, date(2025, 10, 1), date(2025, 12, 31))
H1_2026 = (PeriodType.YEAR_TO_DATE, date(2026, 1, 1), date(2026, 6, 30))
MAR_2026 = (PeriodType.INSTANT, None, date(2026, 3, 31))
DEC_2025 = (PeriodType.INSTANT, None, date(2025, 12, 31))
DEC_2024 = (PeriodType.INSTANT, None, date(2024, 12, 31))
DOCUMENT = uuid.uuid4()


def fact(
    concept: str,
    value: str,
    period: tuple[PeriodType, date | None, date] = Q1_2026,
    currency: str | None = "PKR",
) -> FactInput:
    period_type, start, end = period
    return FactInput(
        fact_id=uuid.uuid4(),
        concept=concept,
        value=Decimal(value),
        currency=currency,
        period_type=period_type,
        period_start=start,
        period_end=end,
        document_id=DOCUMENT,
        page_number=7,
    )


def vendor(
    concept: str,
    value: str,
    period: tuple[PeriodType, date | None, date] = Q1_2026,
    *,
    source: str = "vendor_a",
    precision: str = "1000000",
) -> ThirdPartyInput:
    period_type, start, end = period
    return ThirdPartyInput(
        observation_id=uuid.uuid4(),
        source=source,
        concept=concept,
        value=Decimal(value),
        precision=Decimal(precision),
        currency="PKR",
        period_type=period_type,
        period_start=start,
        period_end=end,
    )


def results(
    *facts: FactInput, sector: str = "FERTILIZER", third_party: tuple[ThirdPartyInput, ...] = ()
) -> list[MetricResult]:
    return calculate(FactSet(facts, third_party), sector_code=sector, fiscal_year_end_month=12)


def one(found: list[MetricResult], key: str, period: object = Q1_2026) -> MetricResult:
    matches = [r for r in found if r.key == key and r.period == period]
    assert len(matches) == 1, [(r.key, r.period, r.status) for r in found if r.key == key]
    return matches[0]


# --- ratios -------------------------------------------------------------------


def test_margin_with_provenance() -> None:
    revenue, gross = fact("revenue", "1000"), fact("gross_profit", "300")
    result = one(results(revenue, gross), "gross_margin")
    assert result.status is MetricStatus.COMPUTED
    assert result.value == Decimal("0.3000000000")
    assert result.formula == "gross_profit / revenue"
    assert {(i.concept, i.value, i.fact_ids) for i in result.inputs} == {
        ("gross_profit", Decimal(300), (gross.fact_id,)),
        ("revenue", Decimal(1000), (revenue.fact_id,)),
    }
    assert all(i.pages == (7,) for i in result.inputs)


def test_missing_input_blocks_and_names_it() -> None:
    result = one(results(fact("gross_profit", "300")), "gross_margin")
    assert result.status is MetricStatus.BLOCKED
    assert result.reason_code == "missing_input"
    assert result.reason == "no verified revenue quarter 2026-01-01..2026-03-31"
    assert result.value is None


def test_quarter_and_cumulative_figures_are_never_combined() -> None:
    found = results(fact("gross_profit", "300", Q1_2026), fact("revenue", "1000", H1_2026))
    assert one(found, "gross_margin", Q1_2026).reason_code == "missing_input"
    assert one(found, "gross_margin", H1_2026).reason_code == "missing_input"


def test_zero_denominator() -> None:
    result = one(results(fact("gross_profit", "0"), fact("revenue", "0")), "gross_margin")
    assert (result.status, result.reason_code) == (MetricStatus.BLOCKED, "zero_denominator")


def test_tax_rate_on_a_loss_is_not_meaningful() -> None:
    found = results(fact("income_tax_expense", "-50"), fact("profit_before_tax", "-200"))
    assert one(found, "effective_tax_rate").reason_code == "negative_denominator"


def test_effective_tax_rate_uses_the_stored_sign() -> None:
    found = results(fact("income_tax_expense", "-280"), fact("profit_before_tax", "1000"))
    assert one(found, "effective_tax_rate").value == Decimal("0.2800000000")


def test_interest_coverage_signs() -> None:
    found = results(fact("profit_before_tax", "900"), fact("finance_costs", "-100"))
    assert one(found, "interest_coverage").value == Decimal("10.0000000000")


def test_no_finance_cost_means_coverage_is_not_computed() -> None:
    found = results(fact("profit_before_tax", "900"), fact("finance_costs", "0"))
    assert one(found, "interest_coverage").reason_code == "zero_denominator"


def test_cash_conversion_on_negative_profit_is_not_meaningful() -> None:
    found = results(
        fact("net_cash_from_operating_activities", "500"), fact("profit_after_tax", "-100")
    )
    assert one(found, "cash_conversion").reason_code == "negative_denominator"


def test_rounding_is_half_even_to_ten_places() -> None:
    found = results(fact("gross_profit", "1"), fact("revenue", "3"))
    assert one(found, "gross_margin").value == Decimal("0.3333333333")


def test_currency_mismatch_blocks() -> None:
    found = results(fact("gross_profit", "1", currency="USD"), fact("revenue", "3"))
    assert one(found, "gross_margin").reason_code == "currency_mismatch"


def test_conflicting_verified_facts_block() -> None:
    found = results(fact("revenue", "1000"), fact("revenue", "1001"), fact("gross_profit", "300"))
    result = one(found, "gross_margin")
    assert result.reason_code == "conflicting_input"
    assert "1000" in (result.reason or "")
    assert "1001" in (result.reason or "")


def test_agreeing_facts_from_two_documents_are_both_cited() -> None:
    first, second = fact("revenue", "1000"), fact("revenue", "1000")
    result = one(results(first, second, fact("gross_profit", "300")), "gross_margin")
    revenue = next(i for i in result.inputs if i.concept == "revenue")
    assert set(revenue.fact_ids) == {first.fact_id, second.fact_id}


# --- amounts and the balance sheet -------------------------------------------


def _balance_sheet(period: tuple[PeriodType, date | None, date] = MAR_2026) -> list[FactInput]:
    return [
        fact("long_term_borrowings", "50527779000", period),
        fact("current_portion_of_long_term_borrowings", "10236683000", period),
        fact("short_term_borrowings", "22481426000", period),
        fact("cash_and_bank_balances", "8911673000", period),
        fact("short_term_investments", "193907058000", period),
        fact("total_assets", "618446892000", period),
    ]


def test_net_debt_is_exact_and_negative_means_net_cash() -> None:
    found = results(*_balance_sheet())
    assert one(found, "gross_borrowings", MAR_2026).value == Decimal("83245888000")
    assert one(found, "net_debt", MAR_2026).value == Decimal("74334215000")
    after_investments = one(found, "net_debt_after_short_term_investments", MAR_2026)
    assert after_investments.value == Decimal("-119572843000")
    assert after_investments.currency == "PKR"


def test_borrowings_to_total_assets() -> None:
    result = one(results(*_balance_sheet()), "borrowings_to_total_assets", MAR_2026)
    assert result.value == (Decimal(83245888000) / Decimal(618446892000)).quantize(Decimal("1e-10"))


def test_equity_is_derived_only_when_not_reported() -> None:
    derived = results(
        fact("total_equity_and_liabilities", "1000", MAR_2026),
        fact("total_liabilities", "600", MAR_2026),
        fact("total_assets", "1000", MAR_2026),
    )
    ratio = one(derived, "equity_ratio", MAR_2026)
    assert ratio.value == Decimal("0.4000000000")
    equity = next(i for i in ratio.inputs if i.concept == "total_equity")
    assert equity.derived_from == "total_equity_and_liabilities - total_liabilities"

    reported = results(
        fact("total_equity", "390", MAR_2026),
        fact("total_equity_and_liabilities", "1000", MAR_2026),
        fact("total_liabilities", "600", MAR_2026),
        fact("total_assets", "1000", MAR_2026),
    )
    assert one(reported, "equity_ratio", MAR_2026).value == Decimal("0.3900000000")


def test_debt_to_equity_on_negative_equity_is_not_meaningful() -> None:
    found = results(*_balance_sheet(), fact("total_equity", "-5", MAR_2026))
    assert one(found, "debt_to_equity", MAR_2026).reason_code == "negative_denominator"


def test_return_on_average_assets_uses_opening_and_closing_balances() -> None:
    found = results(
        fact("profit_after_tax", "30"),
        fact("total_assets", "1000", DEC_2025),
        fact("total_assets", "1400", MAR_2026),
    )
    result = one(found, "return_on_assets")
    assert result.value == Decimal("0.0250000000")  # 30 / 1200, not annualized
    assert {i.period for i in result.inputs if i.concept == "total_assets"} == {DEC_2025, MAR_2026}


def test_return_on_average_assets_needs_the_opening_balance() -> None:
    found = results(fact("profit_after_tax", "30"), fact("total_assets", "1400", MAR_2026))
    result = one(found, "return_on_assets")
    assert result.reason_code == "missing_input"
    assert "2025-12-31" in (result.reason or "")


def test_free_cash_flow_adds_negative_capex() -> None:
    found = results(
        fact("net_cash_from_operating_activities", "14714035000"),
        fact("capital_expenditure", "-16548359000"),
    )
    assert one(found, "free_cash_flow").value == Decimal("-1834324000")


# --- growth -------------------------------------------------------------------


def test_year_on_year_growth() -> None:
    found = results(fact("revenue", "95293909", Q1_2026), fact("revenue", "63636854", Q1_2025))
    result = one(found, "revenue_growth_yoy")
    assert result.value == (Decimal(95293909) / Decimal(63636854) - 1).quantize(Decimal("1e-10"))
    assert [i.period for i in result.inputs] == [Q1_2026, Q1_2025]


def test_quarter_on_quarter_growth() -> None:
    found = results(fact("revenue", "120", Q1_2026), fact("revenue", "100", Q4_2025))
    assert one(found, "revenue_growth_qoq").value == Decimal("0.2000000000")


def test_cumulative_periods_have_no_quarter_on_quarter_growth() -> None:
    found = results(fact("revenue", "200", H1_2026))
    assert not [r for r in found if r.key == "revenue_growth_qoq" and r.period == H1_2026]


def test_growth_from_a_loss_is_not_meaningful() -> None:
    found = results(
        fact("profit_after_tax", "50", Q1_2026), fact("profit_after_tax", "-20", Q1_2025)
    )
    assert one(found, "profit_after_tax_growth_yoy").reason_code == "non_positive_base"


def test_decline_into_a_loss_is_computed() -> None:
    found = results(
        fact("profit_after_tax", "-50", Q1_2026), fact("profit_after_tax", "100", Q1_2025)
    )
    assert one(found, "profit_after_tax_growth_yoy").value == Decimal("-1.5000000000")


def test_change_since_fiscal_year_end() -> None:
    found = results(
        fact("total_assets", "1100", MAR_2026),
        fact("total_assets", "1000", DEC_2025),
        fact("total_assets", "800", DEC_2024),
    )
    assert one(found, "total_assets_change_since_year_end", MAR_2026).value == Decimal(
        "0.1000000000"
    )
    assert one(found, "total_assets_change_since_year_end", DEC_2025).value == Decimal(
        "0.2500000000"
    )


# --- applicability, coverage, reproducibility ---------------------------------


def test_industrial_metrics_do_not_apply_to_banks() -> None:
    found = results(fact("revenue", "1000"), fact("gross_profit", "300"), sector="COMMERCIAL BANKS")
    margin = [r for r in found if r.key == "gross_margin"]
    assert [(r.status, r.period) for r in margin] == [(MetricStatus.NOT_APPLICABLE, None)]


def test_every_metric_reports_something_even_without_facts() -> None:
    found = results()
    assert {r.key for r in found} >= {m.key for m in METRICS}
    assert {r.status for r in found} == {MetricStatus.BLOCKED}


def test_amounts_carry_currency_and_ratios_do_not() -> None:
    found = results(*_balance_sheet())
    assert one(found, "net_debt", MAR_2026).unit is MetricUnit.MONETARY
    assert one(found, "borrowings_to_total_assets", MAR_2026).currency is None


def test_fingerprint_is_order_independent_and_value_sensitive() -> None:
    facts = _balance_sheet()
    assert input_fingerprint(FactSet(facts)) == input_fingerprint(FactSet(reversed(facts)))
    changed = [*facts[:-1], fact("total_assets", "1", MAR_2026)]
    assert input_fingerprint(FactSet(changed)) != input_fingerprint(FactSet(facts))


def test_calculation_is_deterministic() -> None:
    facts = _balance_sheet()
    assert results(*facts) == results(*facts)


@pytest.mark.parametrize("metric", METRICS, ids=lambda m: m.key)
def test_formulas_reference_only_known_concepts(metric: object) -> None:
    from finura.calculations.definitions import DERIVED_CONCEPTS  # noqa: PLC0415
    from finura.normalization.taxonomy import CONCEPTS  # noqa: PLC0415

    known = {c.key for c in CONCEPTS} | set(DERIVED_CONCEPTS)
    assert set(metric.concepts) <= known  # type: ignore[attr-defined]


def test_failed_derivation_explains_both_routes() -> None:
    found = results(
        fact("total_equity_and_liabilities", "1000", MAR_2026),
        fact("total_assets", "1000", MAR_2026),
    )
    reason = one(found, "equity_ratio", MAR_2026).reason or ""
    assert reason.startswith("no verified total_equity at 2026-03-31, and it cannot be derived")
    assert "no verified total_liabilities" in reason


# --- third-party figures in place of missing facts ------------------------------


def test_a_third_party_figure_stands_in_and_makes_the_result_provisional() -> None:
    revenue = vendor("revenue", "1000000000")
    found = results(fact("gross_profit", "300000000"), third_party=(revenue,))
    result = one(found, "gross_margin")
    assert result.status is MetricStatus.COMPUTED
    assert result.provisional
    assert result.value == Decimal("0.3000000000")
    used = next(i for i in result.inputs if i.concept == "revenue")
    assert (used.observation_ids, used.third_party_sources, used.fact_ids) == (
        (revenue.observation_id,),
        ("vendor_a",),
        (),
    )
    assert not next(i for i in result.inputs if i.concept == "gross_profit").third_party


def test_verified_facts_are_used_whenever_they_exist() -> None:
    found = results(
        fact("revenue", "1000"),
        fact("gross_profit", "300"),
        third_party=(vendor("revenue", "2000000000"),),
    )
    result = one(found, "gross_margin")
    assert result.value == Decimal("0.3000000000")
    assert not result.provisional


def test_derivation_from_verified_facts_beats_a_third_party_figure() -> None:
    found = results(
        fact("total_equity_and_liabilities", "1000", MAR_2026),
        fact("total_liabilities", "600", MAR_2026),
        fact("total_assets", "1000", MAR_2026),
        third_party=(vendor("total_equity", "390", MAR_2026),),
    )
    result = one(found, "equity_ratio", MAR_2026)
    assert (result.value, result.provisional) == (Decimal("0.4000000000"), False)


def test_a_derivation_with_a_third_party_part_is_provisional_and_cites_it() -> None:
    liabilities = vendor("total_liabilities", "600", MAR_2026)
    found = results(
        fact("total_equity_and_liabilities", "1000", MAR_2026),
        fact("total_assets", "1000", MAR_2026),
        third_party=(liabilities,),
    )
    result = one(found, "equity_ratio", MAR_2026)
    assert (result.value, result.provisional) == (Decimal("0.4000000000"), True)
    equity = next(i for i in result.inputs if i.concept == "total_equity")
    assert equity.derived_from == "total_equity_and_liabilities - total_liabilities"
    assert equity.observation_ids == (liabilities.observation_id,)
    assert len(equity.fact_ids) == 1


def test_third_party_periods_are_calculated_too() -> None:
    q1_2025 = results(
        third_party=(vendor("revenue", "1000", Q1_2025), vendor("gross_profit", "250", Q1_2025))
    )
    result = one(q1_2025, "gross_margin", Q1_2025)
    assert (result.value, result.provisional) == (Decimal("0.2500000000"), True)


def test_the_most_precise_agreeing_figure_is_used() -> None:
    found = results(
        fact("gross_profit", "300000"),
        third_party=(
            vendor("revenue", "1000000", source="vendor_b", precision="1000000"),
            vendor("revenue", "1000400", source="vendor_a", precision="1000"),
        ),
    )
    result = one(found, "gross_margin")
    used = next(i for i in result.inputs if i.concept == "revenue")
    assert (used.value, used.third_party_sources) == (Decimal("1000400"), ("vendor_a",))


def test_third_party_sources_that_disagree_block() -> None:
    found = results(
        fact("gross_profit", "300000000"),
        third_party=(
            vendor("revenue", "1000000000", source="vendor_a"),
            vendor("revenue", "1100000000", source="vendor_b"),
        ),
    )
    result = one(found, "gross_margin")
    assert (result.status, result.reason_code) == (MetricStatus.BLOCKED, "conflicting_input")
    assert "third-party sources disagree: vendor_a 1000000000, vendor_b 1100000000" in (
        result.reason or ""
    )


def test_a_missing_input_still_names_the_verified_fact_it_lacks() -> None:
    found = results(fact("gross_profit", "300"), third_party=(vendor("revenue", "9", Q1_2025),))
    assert one(found, "gross_margin").reason == "no verified revenue quarter 2026-01-01..2026-03-31"


def test_growth_can_use_a_third_party_base() -> None:
    found = results(fact("revenue", "1200"), third_party=(vendor("revenue", "1000", Q1_2025),))
    growth = one(found, "revenue_growth_yoy")
    assert (growth.value, growth.provisional) == (Decimal("0.2000000000"), True)


def test_third_party_figures_change_the_fingerprint() -> None:
    facts = _balance_sheet()
    figure = vendor("revenue", "1000", Q1_2025)
    assert input_fingerprint(FactSet(facts, [figure])) != input_fingerprint(FactSet(facts))
    changed = ThirdPartyInput(**{**figure.__dict__, "value": Decimal("1001")})
    assert input_fingerprint(FactSet(facts, [changed])) != input_fingerprint(
        FactSet(facts, [figure])
    )
