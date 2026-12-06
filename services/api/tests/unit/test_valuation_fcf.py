"""Free cash flow bases and their checks (``valuation.fcf``) on in-memory inputs.

Synthetic values test each rule; the FFC and EFERT fixtures are their consolidated
figures as Finura held them on 2026-12-06 (mostly third-party), to pin real outcomes.
"""

from dataclasses import replace
from datetime import date
from decimal import Decimal

from finura.calculations.engine import FactInput, FactSet, MetricStatus, ThirdPartyInput
from finura.financials.enums import PeriodType
from finura.valuation import fcf
from finura.valuation.fcf import BaseMethod, Comparability, Severity
from finura.valuation.intrinsic import (
    Assumptions,
    Model,
    Scenario,
    ScenarioAssumptions,
    model_fingerprints,
    value_models,
)
from tests.unit.test_calculations import fact, vendor
from tests.unit.test_valuation import PRICE

OCF, CAPEX, REVENUE = "net_cash_from_operating_activities", "capital_expenditure", "revenue"
PAT, ASSETS = "profit_after_tax", "total_assets"
ON = date(2026, 11, 13)


def year(y: int) -> tuple[PeriodType, date | None, date]:
    return (PeriodType.ANNUAL, date(y, 1, 1), date(y, 12, 31))


def at(y: int) -> tuple[PeriodType, date | None, date]:
    return (PeriodType.INSTANT, None, date(y, 12, 31))


H1_2026 = (PeriodType.YEAR_TO_DATE, date(2026, 1, 1), date(2026, 6, 30))
H1_2025 = (PeriodType.YEAR_TO_DATE, date(2025, 1, 1), date(2025, 6, 30))
Q3_2026 = (PeriodType.QUARTER, date(2026, 7, 1), date(2026, 9, 30))


def years(
    flows: dict[int, tuple[int, int]],
    *,
    revenue: dict[int, int] | None = None,
    assets: dict[int, int] | None = None,
    profit: dict[int, int] | None = None,
) -> list[FactInput]:
    """Verified facts: (operating cash flow, capital expenditure) per fiscal year, and more."""
    found = [
        fact(concept, str(value), year(y))
        for y, (ocf, capex) in flows.items()
        for concept, value in ((OCF, ocf), (CAPEX, capex))
    ]
    found += [fact(REVENUE, str(v), year(y)) for y, v in (revenue or {}).items()]
    found += [fact(PAT, str(v), year(y)) for y, v in (profit or {}).items()]
    found += [fact(ASSETS, str(v), at(y)) for y, v in (assets or {}).items()]
    return found


STEADY = {2021: (100, -40), 2022: (110, -40), 2023: (120, -40), 2024: (130, -40), 2025: (140, -40)}
SALES = {y: 1000 + 50 * (y - 2021) for y in range(2021, 2026)}
ASSET_BASE = {y: 2000 + 100 * (y - 2021) for y in range(2021, 2026)}


def analyse(*facts: object, third_party: tuple[object, ...] = ()) -> fcf.CashFlowAnalysis:
    return fcf.analyse(
        FactSet(facts, third_party),  # type: ignore[arg-type]
        on_or_before=ON,
        year_end_month=12,
    )


def bases(analysis: fcf.CashFlowAnalysis) -> dict[BaseMethod, fcf.FcfBase]:
    return {b.method: b for b in analysis.bases}


def codes(flags: tuple[fcf.Flag, ...]) -> list[tuple[str, str]]:
    return [(f.code, f.subject) for f in flags]


def test_every_base_is_worked_out_independently_and_only_the_last_year_is_primary() -> None:
    found = bases(analyse(*years(STEADY, revenue=SALES, assets=ASSET_BASE)))

    assert [m for m, b in found.items() if b.primary] == [BaseMethod.LAST_FISCAL_YEAR]
    assert {m: (b.status, b.amount) for m, b in found.items()} == {
        BaseMethod.LAST_FISCAL_YEAR: (MetricStatus.COMPUTED, Decimal(100)),
        # The latest period from a fiscal year start is FY2025 itself.
        BaseMethod.TRAILING_TWELVE_MONTHS: (MetricStatus.COMPUTED, Decimal(100)),
        BaseMethod.THREE_YEAR_AVERAGE: (MetricStatus.COMPUTED, Decimal("90.0000000000")),
        BaseMethod.FIVE_YEAR_AVERAGE: (MetricStatus.COMPUTED, Decimal("80.0000000000")),
        # Margins 6%, 6.67%, 7.27%, 7.83%, 8.33%: mean 7.2198% x FY2025 revenue 1,200.
        BaseMethod.NORMALIZED: (MetricStatus.COMPUTED, Decimal("86.6371542000")),
    }
    three = found[BaseMethod.THREE_YEAR_AVERAGE]
    assert three.label == "FY2023 to FY2025"
    assert [(p.label, p.weight.quantize(Decimal("0.0001"))) for p in three.periods] == [
        ("FY2023", Decimal("0.3333")),
        ("FY2024", Decimal("0.3333")),
        ("FY2025", Decimal("0.3333")),
    ]
    assert [b.outcome for b in three.boundaries] == [Comparability.COMPARABLE] * 2
    assert found[BaseMethod.NORMALIZED].normalized_margin == Decimal("0.0721976285")
    assert not any(b.provisional for b in found.values())


def test_trailing_twelve_months_add_the_year_to_date_and_take_off_the_same_months() -> None:
    found = bases(
        analyse(
            *years(STEADY),
            fact(OCF, "70", H1_2026),
            fact(CAPEX, "-30", H1_2026),
            fact(OCF, "60", H1_2025),
            fact(CAPEX, "-15", H1_2025),
        )
    )[BaseMethod.TRAILING_TWELVE_MONTHS]

    # (70 - 30) + (140 - 40) - (60 - 15) = 95
    assert (found.status, found.amount, found.label) == (
        MetricStatus.COMPUTED,
        Decimal(95),
        "12 months to 2026-06-30",
    )
    assert found.period == (PeriodType.ANNUAL, date(2025, 7, 1), date(2026, 6, 30))
    assert [(p.label, p.weight, p.free_cash_flow) for p in found.periods] == [
        ("FY2026 6M", Decimal(1), Decimal(40)),
        ("FY2025", Decimal(1), Decimal(100)),
        ("FY2025 6M", Decimal(-1), Decimal(45)),
    ]
    assert found.flags == ()


def test_trailing_twelve_months_block_without_the_same_months_a_year_earlier() -> None:
    found = bases(analyse(*years(STEADY), fact(OCF, "70", H1_2026), fact(CAPEX, "-30", H1_2026)))[
        BaseMethod.TRAILING_TWELVE_MONTHS
    ]

    assert (found.status, found.reason_code, found.amount) == (
        MetricStatus.BLOCKED,
        "missing_input",
        None,
    )
    assert found.reason is not None
    assert "same months a year earlier" in found.reason
    assert "2025-01-01..2025-06-30" in found.reason  # not FY2025 alone in its place


def test_later_quarters_that_are_not_a_year_to_date_are_flagged() -> None:
    found = bases(
        analyse(
            *years(STEADY),
            fact(OCF, "70", H1_2026),
            fact(CAPEX, "-30", H1_2026),
            fact(OCF, "60", H1_2025),
            fact(CAPEX, "-15", H1_2025),
            fact(OCF, "40", Q3_2026),
        )
    )[BaseMethod.TRAILING_TWELVE_MONTHS]

    assert found.status is MetricStatus.COMPUTED
    assert codes(found.flags) == [("later_periods_not_used", "12 months to 2026-06-30")]


def test_a_missing_year_blocks_the_averages_and_no_older_year_stands_in() -> None:
    flows = {**STEADY, 2020: (90, -40)}
    del flows[2022]
    found = bases(analyse(*years(flows, revenue=SALES, assets=ASSET_BASE)))

    for method in (BaseMethod.FIVE_YEAR_AVERAGE, BaseMethod.NORMALIZED):
        assert (found[method].status, found[method].reason_code) == (
            MetricStatus.BLOCKED,
            "missing_period",
        )
        assert found[method].periods == ()
        assert (found[method].reason or "").startswith("FY2022: no verified")
    # The three latest years are all there.
    assert found[BaseMethod.THREE_YEAR_AVERAGE].status is MetricStatus.COMPUTED
    assert found[BaseMethod.LAST_FISCAL_YEAR].amount == Decimal(100)


def test_a_negative_year_is_averaged_and_flagged_and_a_negative_base_is_blocked() -> None:
    flows = {**STEADY, 2024: (-200, -50)}
    found = analyse(*years(flows, revenue=SALES, assets=ASSET_BASE))
    by_method = bases(found)

    three = by_method[BaseMethod.THREE_YEAR_AVERAGE]
    # (80 - 250 + 100) / 3 is negative: blocked, the amount kept for comparison.
    assert (three.status, three.reason_code) == (MetricStatus.BLOCKED, "negative_base")
    assert three.amount == Decimal("-23.3333333333")
    assert len(three.periods) == 3
    assert ("negative_fcf", "FY2024") in codes(three.flags)
    assert ("negative_fcf", "FY2024") in codes(found.flags)
    assert by_method[BaseMethod.LAST_FISCAL_YEAR].status is MetricStatus.COMPUTED


def test_the_last_fiscal_year_keeps_its_reason_for_a_negative_base() -> None:
    found = bases(analyse(*years({2025: (100, -150)})))[BaseMethod.LAST_FISCAL_YEAR]

    assert (found.status, found.reason_code, found.amount) == (
        MetricStatus.BLOCKED,
        "negative_base",
        Decimal(-50),
    )
    assert found.reason == (
        "free cash flow for the fiscal year to 2025-12-31 is -50; a discounted cash flow from "
        "a zero or negative base is not meaningful"
    )


def test_a_step_in_total_assets_is_a_structural_break_no_average_spans() -> None:
    assets = {**ASSET_BASE, 2024: 3500, 2025: 3600}  # +59% into FY2024: an acquisition?
    found = analyse(*years(STEADY, revenue=SALES, assets=assets))
    by_method = bases(found)

    for method in (
        BaseMethod.THREE_YEAR_AVERAGE,
        BaseMethod.FIVE_YEAR_AVERAGE,
        BaseMethod.NORMALIZED,
    ):
        assert (by_method[method].status, by_method[method].reason_code) == (
            MetricStatus.BLOCKED,
            "structural_break",
        )
    # A single period is not an average: the last year and trailing months still compute.
    assert by_method[BaseMethod.LAST_FISCAL_YEAR].status is MetricStatus.COMPUTED
    assert by_method[BaseMethod.TRAILING_TWELVE_MONTHS].status is MetricStatus.COMPUTED
    (flag,) = [f for f in found.flags if f.code == "structural_break"]
    assert (flag.severity, flag.subject) == (Severity.BLOCKING, "FY2023 to FY2024")
    assert "total assets +59.1%" in flag.message
    # The break is not inside FY2024 to FY2025, nor shown on the last fiscal year.
    assert by_method[BaseMethod.LAST_FISCAL_YEAR].flags == ()


def test_revenue_moving_with_total_assets_steady_is_comparable_and_flagged() -> None:
    sales = {**SALES, 2025: 2000}  # +74%: prices, with the same plant
    found = analyse(*years(STEADY, revenue=sales, assets=ASSET_BASE))

    assert bases(found)[BaseMethod.THREE_YEAR_AVERAGE].status is MetricStatus.COMPUTED
    (flag,) = [f for f in found.flags if f.code == "revenue_step"]
    assert (flag.severity, flag.subject) == (Severity.WARNING, "FY2024 to FY2025")
    assert "taken as prices or volumes" in flag.message


def test_a_revenue_step_without_total_assets_counts_as_a_break() -> None:
    sales = {**SALES, 2025: 2000}
    found = bases(analyse(*years(STEADY, revenue=sales)))

    three = found[BaseMethod.THREE_YEAR_AVERAGE]
    assert (three.status, three.reason_code) == (MetricStatus.BLOCKED, "structural_break")
    assert "total assets are not available" in (three.reason or "")


def test_years_with_neither_revenue_nor_total_assets_cannot_be_averaged() -> None:
    found = bases(analyse(*years(STEADY)))

    three = found[BaseMethod.THREE_YEAR_AVERAGE]
    assert (three.status, three.reason_code) == (MetricStatus.BLOCKED, "comparability_unknown")
    assert ("comparability_unknown", "FY2023 to FY2024") in codes(three.flags)


def test_a_period_that_is_not_a_standard_fiscal_year_is_rejected() -> None:
    # A change of year end: cash flow for July to December 2023 only.
    short = (PeriodType.ANNUAL, date(2023, 7, 1), date(2023, 12, 31))
    found = analyse(*years(STEADY, revenue=SALES, assets=ASSET_BASE), fact(OCF, "60", short))
    by_method = bases(found)

    assert (by_method[BaseMethod.FIVE_YEAR_AVERAGE].reason_code) == "incompatible_period"
    assert (by_method[BaseMethod.THREE_YEAR_AVERAGE].reason_code) == "incompatible_period"
    assert ("irregular_period", "2023-07-01 to 2023-12-31") in codes(found.flags)


def test_a_last_fiscal_year_in_another_month_blocks_the_averages() -> None:
    odd = (PeriodType.ANNUAL, date(2024, 10, 1), date(2025, 9, 30))
    found = bases(analyse(fact(OCF, "100", odd), fact(CAPEX, "-20", odd)))

    assert found[BaseMethod.LAST_FISCAL_YEAR].status is MetricStatus.COMPUTED  # as before
    assert found[BaseMethod.FIVE_YEAR_AVERAGE].reason_code == "incompatible_period"


def test_unusual_free_cash_flow_capital_expenditure_and_profit_are_flagged() -> None:
    flows = {**STEADY, 2023: (400, -40), 2025: (140, -200)}
    found = analyse(
        *years(
            flows,
            revenue=SALES,
            assets=ASSET_BASE,
            profit=dict.fromkeys(range(2021, 2026), 100),
        )
    )

    assert sorted(codes(found.flags)) == [
        ("capex_intensity_change", "FY2025"),  # 3.3% of revenue to 16.7%
        ("fcf_profit_divergence", "FY2023"),  # 360 is 3.6x a profit of 100
        ("fcf_profit_divergence", "FY2025"),  # -60 against a profit of 100
        ("negative_fcf", "FY2025"),
        ("unusually_high_fcf", "FY2023"),  # 360 against a median of 75
    ]
    # Flags explain; they never block an average.
    assert bases(found)[BaseMethod.FIVE_YEAR_AVERAGE].status is MetricStatus.COMPUTED


def test_a_third_party_year_makes_the_base_provisional_and_names_its_source() -> None:
    facts = [
        f
        for f in years(STEADY, revenue=SALES, assets=ASSET_BASE)
        if not (f.concept in {OCF, CAPEX} and f.period == year(2022))
    ]
    third_party = (
        vendor(OCF, "110", year(2022), source="stockanalysis", precision="1"),
        vendor(CAPEX, "-40", year(2022), source="stockanalysis", precision="1"),
    )
    found = bases(analyse(*facts, third_party=third_party))

    three = found[BaseMethod.THREE_YEAR_AVERAGE]
    assert not three.provisional  # FY2023 to FY2025 are verified
    five = found[BaseMethod.FIVE_YEAR_AVERAGE]
    assert five.provisional
    sources = {p.label: p.inputs[0].third_party_sources for p in five.periods}
    assert sources["FY2022"] == ("stockanalysis",)
    assert sources["FY2025"] == ()
    assert all(i.fact_ids for p in five.periods if p.label != "FY2022" for i in p.inputs)


# --- The discounted cash flow on every base, and its fingerprint ----------------------------

BASE = ScenarioAssumptions(Decimal("0.10"), Decimal("0.05"), Decimal("0.02"), Decimal("0.6"))
ASSUMPTIONS = Assumptions(
    forecast_years=2, scenarios={Scenario.BASE: BASE}, dcf_base=fcf.CURRENT_POLICY
)
MODEL_INPUTS = (
    *years(STEADY, revenue=SALES, assets=ASSET_BASE),
    fact("share_capital", "100", at(2025)),  # 10 shares
    fact("eps_basic", "50", year(2025)),
)


def valued(*facts: object) -> tuple[object, dict[Model, str]]:
    valuation = value_models(
        FactSet(facts),  # type: ignore[arg-type]
        price=PRICE,
        face_value=Decimal(10),
        fiscal_year_end_month=12,
        assumptions=ASSUMPTIONS,
    )
    return valuation, model_fingerprints(
        valuation, price=PRICE, face_value=Decimal(10), assumptions=ASSUMPTIONS
    )


def test_the_dcf_is_valued_on_every_base_with_the_primary_first() -> None:
    valuation, _ = valued(*MODEL_INPUTS)
    results = valuation.results  # type: ignore[attr-defined]

    assert [(r.model, r.fcf_base.method if r.fcf_base else None) for r in results] == [
        (Model.DCF, BaseMethod.LAST_FISCAL_YEAR),
        (Model.DDM, None),
        (Model.DCF, BaseMethod.TRAILING_TWELVE_MONTHS),
        (Model.DCF, BaseMethod.THREE_YEAR_AVERAGE),
        (Model.DCF, BaseMethod.FIVE_YEAR_AVERAGE),
        (Model.DCF, BaseMethod.NORMALIZED),
    ]
    last, three = results[0], results[3]
    assert last.primary
    assert not three.primary
    # Per share scales with the base: 90 / 100 of the last year's value.
    assert last.value_per_share is not None
    assert three.value_per_share is not None
    assert abs(three.value_per_share - last.value_per_share * Decimal("0.9")) < Decimal("1e-9")
    assert [i.concept for i in three.inputs][-1] == "share_capital"
    assert three.period == (PeriodType.ANNUAL, date(2023, 1, 1), date(2025, 12, 31))
    assert "mean of (operating cash flow" in three.formula
    tables = valuation.sensitivities  # type: ignore[attr-defined]
    assert [t.base_method for t in tables if t.model is Model.DCF] == list(BaseMethod)


def test_without_shares_every_base_is_still_worked_out_but_not_valued() -> None:
    no_shares = [f for f in MODEL_INPUTS if f.concept != "share_capital"]
    valuation, _ = valued(*no_shares)

    dcf = [r for r in valuation.results if r.model is Model.DCF]  # type: ignore[attr-defined]
    assert {r.reason_code for r in dcf} == {"missing_input"}
    assert all(r.fcf_base is not None and r.fcf_base.amount is not None for r in dcf)


def test_model_fingerprints_are_deterministic_and_per_model() -> None:
    _, first = valued(*MODEL_INPUTS)
    _, reordered = valued(*reversed(MODEL_INPUTS))
    assert first == reordered

    # An older year's cash flow: only the discounted cash flow depends on it.
    older = [
        replace(f, value=Decimal(105)) if (f.concept, f.period) == (OCF, year(2021)) else f
        for f in MODEL_INPUTS
    ]
    _, changed = valued(*older)
    assert (changed[Model.DCF] != first[Model.DCF], changed[Model.DDM] == first[Model.DDM]) == (
        True,
        True,
    )

    # Revenue only moves the checks and the normalised base: still the discounted cash flow's.
    sales = [
        replace(f, value=Decimal(1300)) if (f.concept, f.period) == (REVENUE, year(2025)) else f
        for f in MODEL_INPUTS
    ]
    _, changed = valued(*sales)
    assert changed[Model.DCF] != first[Model.DCF]
    assert changed[Model.DDM] == first[Model.DDM]

    # EPS: only the dividend discount.
    eps = [replace(f, value=Decimal(55)) if f.concept == "eps_basic" else f for f in MODEL_INPUTS]
    _, changed = valued(*eps)
    assert (changed[Model.DCF], changed[Model.DDM] != first[Model.DDM]) == (first[Model.DCF], True)


def test_the_policy_is_part_of_the_assumptions_fingerprint_only_when_recorded() -> None:
    without = replace(ASSUMPTIONS, dcf_base=None)
    assert "dcf_base" not in without.canonical()  # a run made before keeps its fingerprint
    assert '"primary": "last_fiscal_year"' in ASSUMPTIONS.canonical()


# --- FFC and EFERT, consolidated, as held on 2026-12-06 --------------------------------------

Q1_2025 = (PeriodType.QUARTER, date(2025, 1, 1), date(2025, 3, 31))
Q1_2026 = (PeriodType.QUARTER, date(2026, 1, 1), date(2026, 3, 31))
Q2_2026 = (PeriodType.QUARTER, date(2026, 4, 1), date(2026, 6, 30))
HELD_ON = date(2026, 12, 4)
Row = tuple[str, str, tuple[PeriodType, date | None, date], str]


def held(rows: list[Row]) -> FactSet:
    """``(concept, value, period, source)``; "verified" makes a verified fact."""
    facts: list[FactInput] = []
    third_party: list[ThirdPartyInput] = []
    for concept, value, period, source in rows:
        if source == "verified":
            facts.append(fact(concept, value, period))
        else:
            third_party.append(vendor(concept, value, period, source=source, precision="1000"))
    return FactSet(facts, third_party)


FFC: list[Row] = [
    *(
        (OCF, v, year(y), "stockanalysis")
        for y, v in (
            (2021, "24279878000"),
            (2022, "7790487000"),
            (2023, "72099154000"),
            (2024, "128432720000"),
            (2025, "53550844000"),
        )
    ),
    *(
        (CAPEX, v, year(y), "stockanalysis")
        for y, v in (
            (2021, "-4734163000"),
            (2022, "-6609510000"),
            (2023, "-15780719000"),
            (2024, "-13759186000"),
            (2025, "-26076843000"),
        )
    ),
    *(
        (PAT, v, year(y), "stockanalysis")
        for y, v in (
            (2021, "39864637000"),
            (2022, "34370887000"),
            (2023, "47452270000"),
            (2024, "85525344000"),
            (2025, "84946307000"),
        )
    ),
    *(
        (REVENUE, v, year(y), "scstrade")
        for y, v in (
            (2021, "114345150000"),
            (2022, "125678385000"),
            (2023, "181382237000"),
            (2024, "411254410000"),
            (2025, "483807560000"),
        )
    ),
    # FY2021 and FY2023 total assets are left out: the sources disagree, so they don't resolve.
    (ASSETS, "327918622000", at(2022), "stockanalysis"),
    (ASSETS, "573683408000", at(2024), "stockanalysis"),
    (ASSETS, "613298162000", at(2025), "verified"),
    (OCF, "-34265446000", Q1_2025, "verified"),
    (CAPEX, "-5039668000", Q1_2025, "verified"),
    (OCF, "15663952000", Q1_2026, "verified"),
    (CAPEX, "-17139988000", Q1_2026, "verified"),
    (OCF, "1000000000", Q2_2026, "stockanalysis"),  # a later quarter, not a year to date
]

EFERT: list[Row] = [
    *(
        (OCF, v, year(y), "stockanalysis")
        for y, v in (
            (2021, "16381201000"),
            (2022, "31634356000"),
            (2023, "60554681000"),
            (2024, "-3946960000"),
            (2025, "27862002000"),
        )
    ),
    *(
        (CAPEX, v, year(y), "stockanalysis")
        for y, v in (
            (2021, "-10567296000"),
            (2022, "-8377514000"),
            (2023, "-6174436000"),
            (2024, "-9227357000"),
            (2025, "-14444067000"),
        )
    ),
    *(
        (PAT, v, year(y), "stockanalysis")
        for y, v in (
            (2021, "21092657000"),
            (2022, "16003289000"),
            (2023, "26191102000"),
            (2024, "28260238000"),
            (2025, "22628044000"),
        )
    ),
    (ASSETS, "132818383000", at(2021), "verified"),
    (ASSETS, "145413332000", at(2022), "verified"),
    (ASSETS, "160842670000", at(2023), "stockanalysis"),
    (ASSETS, "170602110000", at(2024), "verified"),
    (ASSETS, "199166075000", at(2025), "verified"),
    (OCF, "-11978426000", Q1_2025, "stockanalysis"),
    (CAPEX, "-837189000", Q1_2025, "stockanalysis"),
    (OCF, "-4916320000", Q1_2026, "stockanalysis"),
    (CAPEX, "-11675325000", Q1_2026, "stockanalysis"),
]


def test_ffc_averages_stop_at_the_fy2024_step_in_revenue() -> None:
    found = fcf.analyse(held(FFC), on_or_before=HELD_ON, year_end_month=12)
    by_method = bases(found)

    last = by_method[BaseMethod.LAST_FISCAL_YEAR]
    assert (last.status, last.amount, last.provisional) == (
        MetricStatus.COMPUTED,
        Decimal(27_474_001_000),
        True,
    )
    assert codes(last.flags) == [("fcf_profit_divergence", "FY2025")]  # 0.32x profit
    trailing = by_method[BaseMethod.TRAILING_TWELVE_MONTHS]
    # Q1 2026 (-1,476.0m) + FY2025 (27,474.0m) - Q1 2025 (-39,305.1m)
    assert (trailing.amount, trailing.label) == (
        Decimal(65_303_079_000),
        "12 months to 2026-03-31",
    )
    assert codes(trailing.flags) == [("later_periods_not_used", "12 months to 2026-03-31")]
    for method in (
        BaseMethod.THREE_YEAR_AVERAGE,
        BaseMethod.FIVE_YEAR_AVERAGE,
        BaseMethod.NORMALIZED,
    ):
        assert by_method[method].reason_code == "structural_break"
    breaks = [b for b in found.boundaries if b.outcome is not Comparability.COMPARABLE]
    assert [(b.earlier, b.later, b.revenue_change) for b in breaks] == [
        ("FY2023", "FY2024", Decimal("1.2673356377"))
    ]
    assert sorted(codes(found.flags)) == sorted(
        [
            ("fcf_profit_divergence", "FY2021"),
            ("unusually_low_fcf", "FY2021"),
            ("fcf_profit_divergence", "FY2022"),
            ("unusually_low_fcf", "FY2022"),
            ("unusually_high_fcf", "FY2023"),
            ("capex_intensity_change", "FY2024"),
            ("structural_break", "FY2023 to FY2024"),
            ("unusually_high_fcf", "FY2024"),
            ("fcf_profit_divergence", "FY2025"),
        ]
    )


def test_efert_averages_include_its_negative_fy2024() -> None:
    found = fcf.analyse(held(EFERT), on_or_before=HELD_ON, year_end_month=12)
    by_method = bases(found)

    assert {m: b.amount for m, b in by_method.items() if b.status is MetricStatus.COMPUTED} == {
        BaseMethod.LAST_FISCAL_YEAR: Decimal(13_417_935_000),
        BaseMethod.TRAILING_TWELVE_MONTHS: Decimal(9_641_905_000),
        BaseMethod.THREE_YEAR_AVERAGE: Decimal("18207954333.3333333333"),
        BaseMethod.FIVE_YEAR_AVERAGE: Decimal("16738922000.0000000000"),
    }
    # Total assets alone show the years comparable; there is no revenue for a margin.
    assert [b.outcome for b in found.boundaries] == [Comparability.COMPARABLE] * 4
    normalized = by_method[BaseMethod.NORMALIZED]
    assert (normalized.reason_code, (normalized.reason or "")[:30]) == (
        "missing_period",
        "FY2021: no verified revenue an",
    )
    assert ("negative_fcf", "FY2024") in codes(by_method[BaseMethod.THREE_YEAR_AVERAGE].flags)
    assert all(b.provisional for b in by_method.values() if b.amount is not None)
