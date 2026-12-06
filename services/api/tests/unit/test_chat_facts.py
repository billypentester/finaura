"""The fact sheet and its figure index, on a SYNTHETIC brief."""

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

from finura.briefs.schemas import (
    BriefCompany,
    BriefCoverage,
    BriefLine,
    BriefMetric,
    BriefMetrics,
    BriefModelInput,
    BriefModelValue,
    BriefPeer,
    BriefPrice,
    BriefStatement,
    BriefValuation,
    BriefValuationItem,
    BriefValuationModels,
    BriefValuationYear,
    BriefValue,
    CompanyBriefRead,
    ScopeBasis,
    ValueBasis,
)
from finura.calculations.definitions import Category, MetricUnit
from finura.calculations.engine import MetricStatus
from finura.chat.facts import (
    NO_INTRINSIC_VALUE,
    PERIOD_LABELS,
    fact_sheet,
    grounded_fact_sheet,
    plain_reason,
)
from finura.chat.figures import Direction, PeriodToken, SheetUnit
from finura.financials.enums import FactUnit, PeriodType, StatementScope
from finura.financials.fiscal import Frequency
from finura.financials.schemas import ColumnRead
from finura.financials.statements import Emphasis, StatementKind
from finura.valuation.fcf import BaseMethod, FcfBase, Severity
from finura.valuation.intrinsic import Model, Scenario
from finura.valuation.schemas import (
    FcfBaseRead,
    FcfFlagRead,
    ModelBreakdownRead,
    ModelRunAssumptionsRead,
    ModelStalenessRead,
    SensitivityRead,
    StaleReason,
)

TRAILING = (PeriodType.ANNUAL, date(2025, 4, 1), date(2026, 3, 31), "12 months to 2026-03-31")
AT_MARCH = (PeriodType.INSTANT, None, date(2026, 3, 31), "at 2026-03-31")
FY2025 = (PeriodType.ANNUAL, date(2024, 7, 1), date(2025, 6, 30), "FY2025")
NAMES = {
    "pe_trailing": "P/E (trailing twelve months)",
    "pe_last_fiscal_year": "P/E (last fiscal year)",
    "price_to_book": "Price to book",
}
Period = tuple[PeriodType | None, date | None, date | None, str | None]
NO_PERIOD: Period = (None, None, None, None)


def item(
    key: str, value: str | None, period: Period = NO_PERIOD, *, unit: MetricUnit = MetricUnit.TIMES
) -> BriefValuationItem:
    period_type, start, end, label = period
    return BriefValuationItem(
        key=key,
        name=NAMES.get(key, key),
        unit=unit,
        status=MetricStatus.BLOCKED if value is None else MetricStatus.COMPUTED,
        value=None if value is None else Decimal(value),
        reason="no verified share_capital" if value is None else None,
        provisional=False,
        period_type=period_type,
        period_start=start,
        period_end=end,
        period_label=label,
    )


def valuation(*items: BriefValuationItem, current: bool = True) -> BriefValuation:
    return BriefValuation(
        run_id=uuid.uuid4(),
        valuation_version="val-0.2.0",
        price_date=date(2026, 11, 27),
        price=Decimal(300),
        latest_is_current=current,
        items=list(items),
    )


def year(label: str, pe: str | None, pb: str | None) -> BriefValuationYear:
    return BriefValuationYear(
        fiscal_year=label,
        period_end=date(int(label[2:]), 6, 30),
        price_date=date(int(label[2:]), 6, 30),
        price=Decimal(100),
        items=[item("pe_last_fiscal_year", pe), item("price_to_book", pb)],
    )


def brief() -> CompanyBriefRead:
    return CompanyBriefRead(
        brief_version="brief-0.5.0",
        scope_basis=ScopeBasis.LATEST_VERIFIED,
        coverage=BriefCoverage(
            verified_facts=0, latest_period_end=None, pending_review=0, blocked=0, documents=0
        ),
        dividend_source="owner_market_database",
        dividends=[],
        disclaimer="Research data, not investment advice.",
        company=BriefCompany(
            symbol="SYNTH",
            name="Synthetic Exploration Limited",
            sector_code="OIL",
            sector_name="Oil and gas exploration",
            fiscal_year_end_month=6,
            reporting_currency="PKR",
            face_value=Decimal(10),
        ),
        statement_scope=StatementScope.UNCONSOLIDATED,
        currency="PKR",
        price=None,
        valuation=valuation(
            item("pe_trailing", "5.5", TRAILING), item("price_to_book", "0.88", AT_MARCH)
        ),
        valuation_models=None,
        valuation_history=[
            year("FY2026", "5.94", "0.95"),
            year("FY2025", "2.5", None),
            year("FY2024", "4", None),
        ],
        peers=[
            BriefPeer(
                symbol="PEER1",
                name="Peer One",
                statement_scope=StatementScope.CONSOLIDATED,
                valuation=valuation(
                    item("pe_trailing", "9.9", FY2025), item("price_to_book", None)
                ),
            ),
            BriefPeer(
                symbol="PEER2",
                name="Peer Two",
                statement_scope=StatementScope.CONSOLIDATED,
                valuation=None,
            ),
        ],
        metrics=None,
        statements=[],
        dividend_analysis=None,
        caveats=[],
        generated_at=datetime(2026, 11, 30, tzinfo=UTC),
    )


def model_input(
    concept: str, value: str, period: Period, *, unit: FactUnit, third_party: bool = False
) -> BriefModelInput:
    period_type, start, end, label = period
    assert period_type is not None
    assert end is not None
    assert label is not None
    return BriefModelInput(
        concept=concept,
        unit=unit,
        value=Decimal(value),
        period_type=period_type,
        period_start=start,
        period_end=end,
        period_label=label,
        derived_from=None,
        third_party_sources=["scstrade"] if third_party else [],
    )


DCF_INPUTS = [
    model_input(
        "net_cash_from_operating_activities",
        "1500000000",
        FY2025,
        unit=FactUnit.MONETARY,
        third_party=True,
    ),
    model_input("capital_expenditure", "-500000000", FY2025, unit=FactUnit.MONETARY),
    model_input("share_capital", "100000000", AT_MARCH, unit=FactUnit.MONETARY),
]
DDM_INPUTS = [
    model_input("eps_trailing_twelve_months", "50", TRAILING, unit=FactUnit.MONETARY_PER_SHARE)
]


def model_value(
    model: Model,
    scenario: Scenario,
    value: str | None,
    difference: str | None = None,
    breakdown: tuple[str, str, str] | None = None,
) -> BriefModelValue:
    period_type, start, end, label = FY2025 if model is Model.DCF else TRAILING
    base, forecast, terminal = breakdown or (None, None, None)
    return BriefModelValue(
        model=model,
        scenario=scenario,
        name="Discounted cash flow (equity)" if model is Model.DCF else "Dividend discount",
        status=MetricStatus.COMPUTED if value else MetricStatus.BLOCKED,
        value_per_share=Decimal(value) if value else None,
        difference_to_price=Decimal(difference) if difference else None,
        reason=None if value else "no balance sheet with share_capital before the price date",
        provisional=model is Model.DCF and value is not None,
        period_type=period_type if value else None,
        period_start=start if value else None,
        period_end=end if value else None,
        period_label=label if value else None,
        breakdown=(
            ModelBreakdownRead(
                base=Decimal(base),
                present_value_forecast=Decimal(forecast),
                present_value_terminal=Decimal(terminal),
                equity_value=None,
            )
            if base and forecast and terminal
            else None
        ),
        inputs=(DCF_INPUTS if model is Model.DCF else DDM_INPUTS) if value else [],
    )


def assumptions(cost_of_equity: str = "0.17", **recorded: object) -> ModelRunAssumptionsRead:
    base = {
        "cost_of_equity": cost_of_equity,
        "growth_rate": "0.08",
        "terminal_growth_rate": "0.05",
        "payout_ratio": "0.6",
    }
    return ModelRunAssumptionsRead.model_validate(
        {
            "forecast_years": 5,
            "scenarios": {"bear": {**base, "cost_of_equity": "0.19"}, "base": base, "bull": None},
            **recorded,
        }
    )


INPUTS_CHANGED = ModelStalenessRead(
    reason=StaleReason.INPUTS_CHANGED,
    models=[Model.DCF, Model.DDM],
    message="the price or inputs changed after this run",
)


def payout_provenance(*, eps_sources: tuple[list[str], ...] = ([], [])) -> dict[str, object]:
    """A stored worked-out payout: FY2024 and FY2025, each year's EPS from ``eps_sources``."""
    return {
        "method": "average_of_matched_years",
        "defaults_version": "market-2026-12-05",
        "payout_ratio": "0.6",
        "capped": False,
        "dividend_source": "owner_market_database",
        "distribution_source": "scstrade",
        "years": [
            {
                "fiscal_year": f"FY{year}",
                "period_end": f"{year}-12-31",
                "payout_ratio": "0.6",
                "dividend_per_share": "30",
                "adjustment_factor": "1",
                "dividends": [
                    {
                        "event_id": str(uuid.uuid4()),
                        "ex_date": f"{year + 1}-03-06",
                        "dividend_per_share": "30",
                    }
                ],
                "distribution_observation_ids": [str(uuid.uuid4())],
                "eps": "50",
                "eps_fact_ids": [] if sources else [str(uuid.uuid4())],
                "eps_observation_ids": [str(uuid.uuid4())] if sources else [],
                "eps_third_party_sources": sources,
            }
            for year, sources in zip((2024, 2025), eps_sources, strict=True)
        ],
        "scenarios": ["bear", "base"],
        "third_party": True,
        "third_party_sources": ["owner_market_database", "scstrade"],
    }


def sensitivity(model: Model) -> SensitivityRead:
    rates = [Decimal(r) for r in ("0.15", "0.16", "0.17", "0.18", "0.19")]
    growths = [Decimal(g) for g in ("0.040", "0.045", "0.050", "0.055", "0.060")]
    scale = Decimal(1) if model is Model.DCF else Decimal(2)
    values: list[list[Decimal | None]] = [
        [Decimal(150 + 10 * (2 - r) + 3 * (g - 2)) * scale for g in range(5)] for r in range(5)
    ]
    values[0][4] = None  # a rate not above terminal growth
    return SensitivityRead(
        model=model, cost_of_equity=rates, terminal_growth_rate=growths, values=values
    )


def models(
    *,
    note: str | None = None,
    stale: list[ModelStalenessRead] | None = None,
    recorded: ModelRunAssumptionsRead | None = None,
) -> BriefValuationModels:
    return BriefValuationModels(
        run_id=uuid.uuid4(),
        model_version="model-0.1.0",
        price_date=date(2026, 11, 27),
        price=Decimal(300),
        latest_is_current=not stale,
        stale_reasons=stale or [],
        assumptions=recorded or assumptions(),
        note=note,
        items=[
            model_value(
                Model.DCF, Scenario.BEAR, "120", "-0.6", ("1000000000", "500000000", "700000000")
            ),
            model_value(
                Model.DCF, Scenario.BASE, "150", "-0.5", ("1000000000", "600000000", "900000000")
            ),
            model_value(Model.DDM, Scenario.BEAR, "250", "-0.1666666667", ("30", "90", "160")),
            model_value(Model.DDM, Scenario.BASE, "360", "0.2", ("30", "100", "260")),
        ],
        sensitivities=[sensitivity(Model.DCF), sensitivity(Model.DDM)],
    )


def with_models(**changes: object) -> CompanyBriefRead:
    return brief().model_copy(update={"valuation_models": models(), **changes})


def test_peers_history_and_the_comparison_finura_worked_out() -> None:
    sheet = fact_sheet(brief())

    assert NO_INTRINSIC_VALUE in sheet
    assert (
        "- PEER1 (consolidated, close of 2026-11-27): P/E (trailing twelve months), FY2025: 9.90x; "
        "Price to book: not available"
    ) in sheet
    assert "- PEER2: no valuation run" in sheet
    assert (
        "- FY2025 (close of 2025-06-30, PKR 100.00): P/E (last fiscal year): 2.50x; "
        "Price to book: not available"
    ) in sheet
    # The peer reports other statements, and the comparison says so.
    assert (
        "- P/E (trailing twelve months): 5.50x now; own past fiscal year ends (FY2024 to FY2026) "
        "2.50x to 5.94x, now above 2 of those 3; the lowest of 2 with its sector peers "
        "(SYNTH unconsolidated, PEER1 consolidated)"
    ) in sheet
    # Only one year has a price to book, and no peer has one.
    assert sheet.endswith(
        "- Price to book: 0.88x now; own past fiscal year ends (FY2026) 0.95x, "
        "now above 0 of those 1"
    )


def test_every_multiple_names_the_period_of_its_inputs() -> None:
    sheet = fact_sheet(brief())

    assert "- P/E (trailing twelve months), 12 months to 2026-03-31: 5.50x" in sheet
    assert "- Price to book, at 2026-03-31: 0.88x" in sheet


def test_without_a_model_run_the_sheet_says_how_finura_would_value_it() -> None:
    sheet = fact_sheet(brief())

    assert NO_INTRINSIC_VALUE in sheet
    assert "market-default assumptions" in NO_INTRINSIC_VALUE
    assert "once the owner enters" not in sheet
    assert "entered by the owner" not in sheet


def test_assumptions_come_from_the_run_not_from_its_note() -> None:
    # A note left over from other rates: the sheet states the rates the run used.
    contradicting = with_models(valuation_models=models(note="Cost of equity 18.85% (defaults)."))
    sheet = fact_sheet(contradicting)

    assert "Assumptions used by the run (5 forecast years; rates a year)" in sheet
    assert (
        "- Base case: cost of equity 17.00%; growth 8.00% for 5 years, then terminal growth "
        "5.00%; payout 60.00% (dividend discount only)"
    ) in sheet
    assert "- Bear case: cost of equity 19.00%;" in sheet
    assert "Bull case" not in sheet  # the run has no bull case
    assert (
        "Note stored with the run (free text; the assumptions above are the ones used): "
        "Cost of equity 18.85% (defaults)."
    ) in sheet

    without_note = fact_sheet(with_models())
    assert "Note stored with the run" not in without_note
    assert "- Base case: cost of equity 17.00%;" in without_note


def test_models_show_their_inputs_bases_present_values_and_terminal_share() -> None:
    sheet = fact_sheet(with_models())

    assert (
        "Intrinsic value per share, calculated by Finura at the close of 2026-11-27 (PKR 300.00). "
        "These are estimates that depend on the assumptions below, not fair values or price "
        "targets."
    ) in sheet
    assert "Discounted cash flow (equity). Method: grows one fiscal year's free cash flow" in sheet
    assert "Cash and investments are not added" in sheet
    assert (
        "- Inputs: net cash from operating activities FY2025: PKR 1,500.0m [3p]; capital "
        "expenditure FY2025: PKR -500.0m; share capital at 2026-03-31: PKR 100.0m"
    ) in sheet
    assert "- Base: free cash flow FY2025: PKR 1,000.0m [prov]" in sheet
    assert (
        "- Base case: PKR 150.00 per share; 50.00% below the run's price; present value of the "
        "forecast years PKR 600.0m, of the terminal value PKR 900.0m (terminal value 60.00% of "
        "the total) [prov]"
    ) in sheet
    assert "The base is not the dividend actually paid." in sheet
    assert "- Inputs: trailing-twelve-month EPS 12 months to 2026-03-31: PKR 50.00" in sheet
    assert "- Base: dividend of EPS x payout, every case: PKR 30.00" in sheet
    assert (
        "- Base case: PKR 360.00 per share; 20.00% above the run's price; present value of the "
        "forecast years PKR 100.00, of the terminal value PKR 260.00 (terminal value 72.22% of "
        "the total) per share"
    ) in sheet


def test_sensitivity_says_how_the_base_case_moves_and_is_not_a_value() -> None:
    sheet = fact_sheet(with_models())

    assert (
        "- Sensitivity of the base case, PKR per share (how the base case moves with one "
        "assumption; no cell is a fair value): cost of equity 15.00% gives 170.00 and 19.00% "
        "gives 130.00 (terminal growth 5.00%); terminal growth 4.00% gives 144.00 and 6.00% "
        "gives 156.00 (cost of equity 17.00%); every cell 124.00 to 173.00"
    ) in sheet


def test_a_blocked_model_gives_its_reason_in_every_case() -> None:
    blocked = models().model_copy(
        update={
            "items": [
                model_value(Model.DCF, Scenario.BASE, None),
                model_value(Model.DDM, Scenario.BASE, "360", "0.2", ("30", "100", "260")),
            ],
            "sensitivities": [sensitivity(Model.DDM)],
        }
    )
    sheet = fact_sheet(with_models(valuation_models=blocked))

    assert (
        "- Base case: not available (no balance sheet with share capital before the price date)"
    ) in sheet
    assert sheet.count("- Sensitivity of the base case") == 1


def test_out_of_date_runs_and_a_newer_close_are_said() -> None:
    stale = with_models(
        valuation=valuation(item("pe_trailing", "5.5", TRAILING), current=False),
        valuation_models=models(stale=[INPUTS_CHANGED]),
        price=BriefPrice(
            trade_date=date(2026, 12, 4), price=Decimal(310), currency="PKR", source="sarmaaya"
        ),
    )
    sheet = fact_sheet(stale)

    assert (
        "Valuation multiples at the close of 2026-11-27 (out of date: the price or inputs "
        "changed after this run)"
    ) in sheet
    assert "(PKR 300.00) (out of date: the price or inputs changed after this run)." in sheet
    assert (
        "The run's price is not the latest close (that is 2026-12-04); its comparisons with the "
        "price are with the run's price."
    ) in sheet


def test_the_index_records_what_each_figure_measures() -> None:
    sheet = grounded_fact_sheet(with_models())
    by_label = {(f.entity, f.label, f.written): f for f in sheet.figures}

    trailing = by_label[("SYNTH", "P/E (trailing twelve months)", "5.50x")]
    assert trailing.unit is SheetUnit.TIMES
    assert trailing.subjects == {"pe", "pe_trailing"}
    assert trailing.period == "12 months to 2026-03-31"
    # A dated period also names its fiscal year (FY2026 for a June year end).
    assert trailing.periods == {
        PeriodToken(day=date(2026, 3, 31)),
        PeriodToken(fiscal_year=2026),
    }
    peer = by_label[("PEER1", "P/E (trailing twelve months)", "9.90x")]
    assert peer.periods == {PeriodToken(fiscal_year=2025)}

    dcf_gap = by_label[
        ("SYNTH", "Discounted cash flow (equity) against the run's price (below)", "50.00%")
    ]
    assert (dcf_gap.model, dcf_gap.scenario, dcf_gap.direction) == (
        Model.DCF,
        Scenario.BASE,
        Direction.BELOW,
    )
    assert {"intrinsic", "dcf"} <= dcf_gap.subjects
    ddm_value = by_label[("SYNTH", "Dividend discount value per share", "PKR 360.00")]
    assert ddm_value.value == Decimal("360.00")
    assert ddm_value.subjects == {"intrinsic", "ddm"}
    cost = [f for f in sheet.figures if f.label == "Cost of equity"]
    assert [(f.written, f.scenario) for f in cost] == [
        ("19.00%", Scenario.BEAR),
        ("17.00%", Scenario.BASE),
    ]
    cells = [f for f in sheet.figures if f.sensitivity]
    assert cells
    assert all(f.unit is SheetUnit.PKR and "sensitivity" in f.subjects for f in cells)
    # Every figure indexed is written in the sheet.
    assert all(f.written in sheet.text for f in sheet.figures)
    assert sheet.entities == ("SYNTH", "PEER1", "PEER2")


def test_reasons_name_lines_and_spell_out_periods() -> None:
    assert plain_reason(
        "trailing EPS to 2025-03-31 needs the year to date: no verified eps_basic annual "
        "2024-01-01..2024-12-31"
    ) == (
        "trailing EPS to 2025-03-31 needs the year to date: no verified earnings per share, "
        "basic for the year to 2024-12-31"
    )
    assert plain_reason("no verified long_term_borrowings at 2026-09-30") == (
        "no verified long-term borrowings at 2026-09-30"
    )
    assert plain_reason("no verified capital_expenditure year_to_date 2025-07-01..2026-03-31") == (
        "no verified capital expenditure for 2025-07-01 to 2026-03-31"
    )
    # A key no statement line names is still made readable.
    assert plain_reason("no verified some_new_concept") == "no verified some new concept"


def metric(name: str, end: date, value: str = "0.25") -> BriefMetric:
    return BriefMetric(
        key=name,
        name=name,
        category=Category.PROFITABILITY,
        unit=MetricUnit.RATIO,
        period_type=PeriodType.QUARTER,
        period_start=None,
        period_end=end,
        period_label=f"to {end}",
        value=Decimal(value),
        provisional=False,
    )


def test_metrics_last_calculable_long_ago_are_listed_apart() -> None:
    synthetic = brief().model_copy(
        update={
            "metrics": BriefMetrics(
                run_id=uuid.uuid4(),
                calculation_version="calc-0.2.0",
                created_at=datetime(2026, 11, 30, tzinfo=UTC),
                latest_is_current=True,
                items=[
                    metric("Gross margin", date(2026, 9, 30)),
                    metric("Free cash flow margin", date(2025, 9, 30)),
                    metric("Operating margin", date(2019, 3, 31), "0.52"),
                ],
            )
        }
    )
    sheet = fact_sheet(synthetic)

    latest, older = sheet.split("Metrics with no value for a recent period")
    assert "- Gross margin (to 2026-09-30): 25.00%" in latest
    assert "- Free cash flow margin (to 2025-09-30): 25.00%" in latest  # a year old: still recent
    assert "Operating margin" not in latest
    assert "- Operating margin (to 2019-03-31): 52.00%" in older


def column(label: str, end: date, period_type: PeriodType) -> ColumnRead:
    return ColumnRead(label=label, period_type=period_type, period_start=None, period_end=end)


def cash_flow(frequency: Frequency, columns: list[ColumnRead], values: list[str]) -> BriefStatement:
    return BriefStatement(
        statement=StatementKind.CASH_FLOW,
        title="Cash flow",
        frequency=frequency,
        columns=columns,
        lines=[
            BriefLine(
                key="net_cash_from_operating_activities",
                label="Net cash from operating activities",
                section=None,
                emphasis=Emphasis.TOTAL,
                values=[
                    BriefValue(
                        value=Decimal(value) * 1_000_000,
                        unit=FactUnit.MONETARY,
                        basis=ValueBasis.VERIFIED,
                        fact_id=None,
                        document_id=None,
                        page_number=None,
                        source=None,
                        scope_confirmed=None,
                    )
                    for value in values
                ],
            )
        ],
    )


def test_quarterly_columns_repeating_a_fiscal_year_are_left_to_the_annual_view() -> None:
    year_end, last_year_end = date(2026, 6, 30), date(2025, 6, 30)
    synthetic = brief().model_copy(
        update={
            "coverage": BriefCoverage(
                verified_facts=2,
                latest_period_end=date(2026, 9, 30),
                pending_review=0,
                blocked=0,
                documents=1,
            ),
            "statements": [
                cash_flow(
                    Frequency.ANNUAL,
                    [
                        column("FY2026", year_end, PeriodType.ANNUAL),
                        column("FY2025", last_year_end, PeriodType.ANNUAL),
                    ],
                    ["160", "40"],
                ),
                # The cumulative view: the fiscal year, then the quarter after it.
                cash_flow(
                    Frequency.QUARTERLY,
                    [
                        column("FY2026", year_end, PeriodType.ANNUAL),
                        column("FY2027 Q1", date(2026, 9, 30), PeriodType.QUARTER),
                    ],
                    ["160", "25"],
                ),
            ],
        }
    )
    sheet = grounded_fact_sheet(synthetic)

    assert PERIOD_LABELS in sheet.text
    assert "Latest verified figures: to 2026-09-30." in sheet.text
    assert (
        "Cash flow, annual (PKR m unless stated)\n"
        "Net cash from operating activities: FY2026 160.0; FY2025 40.0"
    ) in sheet.text
    assert (
        "Cash flow, quarterly (PKR m unless stated)\n"
        "Net cash from operating activities: FY2027 Q1 25.0"
    ) in sheet.text
    quarter = [f for f in sheet.figures if f.period == "FY2027 Q1"]
    assert [(f.written, f.subjects) for f in quarter] == [
        ("25.0", frozenset({"operating_cash_flow"}))
    ]


def test_the_payout_source_and_defaults_are_said() -> None:
    recorded = assumptions(
        "0.1885",
        defaults_version="market-2026-12-05",
        payout_provenance=payout_provenance(eps_sources=([], ["stockanalysis"])),
    )
    sheet = fact_sheet(with_models(valuation_models=models(recorded=recorded)))

    assert "- The rates are Finura's market defaults market-2026-12-05." in sheet
    assert (
        "- Payout ratio: the average of the FY2024, FY2025 payout ratios (market defaults "
        "market-2026-12-05), from third-party dividends (owner_market_database, matched to "
        "scstrade's yearly totals) and verified EPS for FY2024; third-party EPS for FY2025, so "
        "the dividend discount is provisional [prov]."
    ) in sheet


def test_a_payout_used_in_some_cases_only_names_them() -> None:
    provenance = {**payout_provenance(), "scenarios": ["base"], "capped": True}
    recorded = assumptions(payout_provenance=provenance)
    sheet = fact_sheet(with_models(valuation_models=models(recorded=recorded)))
    assert "- Payout ratio (base case only): the average of the FY2024, FY2025 payout " in sheet
    assert "payout ratios, capped at 100% (market defaults" in sheet


def test_the_owners_payout_is_said_and_unrecorded_payouts_are_not() -> None:
    entered = assumptions(payout_provenance={"method": "entered"})
    assert "- Payout ratio: entered by the owner." in fact_sheet(
        with_models(valuation_models=models(recorded=entered))
    )
    legacy = fact_sheet(with_models())  # a run made before payouts were recorded
    assert "Payout ratio:" not in legacy
    assert "market defaults" not in legacy


def test_a_payout_change_marks_only_the_dividend_discount_out_of_date() -> None:
    changed = ModelStalenessRead(
        reason=StaleReason.PAYOUT_CHANGED,
        models=[Model.DDM],
        message="the dividends or EPS behind its 60.00% payout changed (now 55.00%)",
    )
    sheet = fact_sheet(with_models(valuation_models=models(stale=[changed])))

    assert "(PKR 300.00). These are estimates" in sheet  # the run itself is not marked
    assert "\nDiscounted cash flow (equity). Method:" in sheet
    assert (
        "\nDividend discount (out of date: the dividends or EPS behind its 60.00% payout "
        "changed (now 55.00%)). Method:"
    ) in sheet


def fcf_base(
    method: BaseMethod,
    label: str,
    amount: str | None,
    *,
    primary: bool = False,
    reason: str | None = None,
    flags: list[FcfFlagRead] | None = None,
) -> FcfBaseRead:
    base = FcfBase(
        method,
        MetricStatus.BLOCKED if reason else MetricStatus.COMPUTED,
        label,
        None,
        primary=primary,
    )
    return FcfBaseRead(
        method=method,
        name=base.name,
        formula=base.formula,
        label=label,
        primary=primary,
        selection=base.selection,
        status=base.status,
        amount=Decimal(amount) if amount else None,
        reason_code="structural_break" if reason else None,
        reason=reason,
        periods=[],
        trailing_revenue=None,
        normalized_margin=None,
        flags=flags or [],
        boundaries=[],
        provisional=amount is not None,
        policy_version="dcf-base-0.1.0",
        checks_version="fcf-checks-0.1.0",
    )


BREAK = FcfFlagRead(
    code="structural_break",
    severity=Severity.BLOCKING,
    subject="FY2023 to FY2024",
    period_end=date(2024, 12, 31),
    message="possible structural break from FY2023 to FY2024: revenue +126.7% (flagged at "
    "+50% / -33%), and total assets are not available for both years",
)
DIVERGENCE = FcfFlagRead(
    code="fcf_profit_divergence",
    severity=Severity.WARNING,
    subject="FY2025",
    period_end=date(2025, 12, 31),
    message="FY2025 free cash flow PKR 1,000.0m is 0.32x profit after tax",
)


def with_bases() -> CompanyBriefRead:
    """The model run with its free cash flow bases: the primary and two alternatives."""
    run = models()
    primary = fcf_base(
        BaseMethod.LAST_FISCAL_YEAR, "FY2025", "1000000000", primary=True, flags=[DIVERGENCE]
    )
    trailing = fcf_base(BaseMethod.TRAILING_TWELVE_MONTHS, "12 months to 2026-03-31", "1100000000")
    three = fcf_base(
        BaseMethod.THREE_YEAR_AVERAGE,
        "FY2023 to FY2025",
        None,
        reason=BREAK.message + "; a base is never averaged across years not shown comparable",
        flags=[BREAK, DIVERGENCE],
    )
    items = [
        item.model_copy(update={"fcf_base": primary}) if item.model is Model.DCF else item
        for item in run.items
    ]
    for scenario, value in ((Scenario.BEAR, "101.50"), (Scenario.BASE, "111.25")):
        items.append(
            model_value(Model.DCF, scenario, value).model_copy(
                update={
                    "base_method": BaseMethod.TRAILING_TWELVE_MONTHS,
                    "primary": False,
                    "fcf_base": trailing,
                    "period_label": trailing.label,
                }
            )
        )
    for scenario in (Scenario.BEAR, Scenario.BASE):
        items.append(
            model_value(Model.DCF, scenario, None).model_copy(
                update={
                    "base_method": BaseMethod.THREE_YEAR_AVERAGE,
                    "primary": False,
                    "fcf_base": three,
                    "reason": three.reason,
                }
            )
        )
    return with_models(valuation_models=run.model_copy(update={"items": items}))


def test_alternative_bases_are_listed_apart_as_comparison_with_the_checks() -> None:
    sheet = grounded_fact_sheet(with_bases())

    assert (
        "- Base: last fiscal year, FY2025. Primary (policy dcf-base-0.1.0): the discounted "
        "cash flow's value is the one on this base" in sheet.text
    )
    assert "- Free cash flow checks (Finura's fixed rules, fcf-checks-0.1.0;" in sheet.text
    assert (
        "  - [no average spans this] possible structural break from FY2023 to FY2024: "
        "revenue +126.7%" in sheet.text
    )
    assert sheet.text.count("is 0.32x profit after tax") == 1  # once, not per base
    assert "Present them as alternatives, all of them, never one alone as the value:" in sheet.text
    assert (
        "  - Trailing twelve months, 12 months to 2026-03-31: free cash flow PKR 1,100.0m; "
        "bear PKR 101.50, base PKR 111.25 per share [prov]" in sheet.text
    )
    assert "  - Three-year average, FY2023 to FY2025: not available (possible structural" in (
        sheet.text
    )
    # The primary's cases are the model's; the alternatives' are indexed as such.
    alternative = next(f for f in sheet.figures if f.written == "PKR 111.25")
    assert (alternative.model, alternative.scenario, alternative.dcf_base) == (
        Model.DCF,
        Scenario.BASE,
        BaseMethod.TRAILING_TWELVE_MONTHS,
    )
    assert alternative.alternative
    primary = next(f for f in sheet.figures if f.written == "PKR 150.00")
    assert (primary.dcf_base, primary.alternative) == (BaseMethod.LAST_FISCAL_YEAR, False)
