"""The answer checker, against the figure index of a SYNTHETIC fact sheet.

The sheet (tests/unit/test_chat_facts.py) has, among others: P/E (trailing
twelve months) 5.50x for the 12 months to 2026-03-31, price to book 0.88x,
PEER1's P/E 9.90x, a model run at PKR 300.00 with a base-case DCF of PKR 150.00
(50.00% below the price), a bear-case DCF of PKR 120.00, a base-case dividend
discount of PKR 360.00 (20.00% above), free cash flow of PKR 1,000.0m, a base
cost of equity of 17.00% and sensitivity cells such as PKR 170.00.
"""

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

from finura.briefs.schemas import BriefMetric, BriefMetrics
from finura.calculations.definitions import Category, MetricUnit
from finura.chat.checker import FigureCheck, FigureIssue, check_figures, unsupported_figures
from finura.chat.facts import grounded_fact_sheet
from finura.chat.figures import FactSheet
from finura.financials.enums import PeriodType
from finura.financials.fiscal import Frequency
from tests.unit.test_chat_facts import cash_flow, column, models, with_bases, with_models

SHEET: FactSheet = grounded_fact_sheet(
    with_models(valuation_models=models(note="Cost of equity 18.85% (defaults)."))
)


def check(answer: str, question: str = "") -> list[tuple[str, FigureIssue]]:
    return [(c.figure, c.issue) for c in check_figures(answer, SHEET, question)]


def only(answer: str, question: str = "") -> FigureCheck:
    (found,) = check_figures(answer, SHEET, question)
    return found


def test_a_correct_answer_has_nothing_to_report() -> None:
    answer = (
        "SYNTH's trailing P/E is 5.50x for the 12 months to 2026-03-31, the lowest of 2 against "
        "PEER1's 9.90x, and its price to book is 0.88x.\n"
        "- The discounted cash flow base case is PKR 150.00 per share, 50.00% below the run's "
        "price of PKR 300.00; the bear case is PKR 120.00.\n"
        "- It grows FY2025 free cash flow of PKR 1,000.0m at 8.00% for 5 years, then 5.00%, at "
        "a 17.00% cost of equity; the terminal value is 60.00% of the total.\n"
        "- The dividend discount base case is PKR 360.00, 20.00% above the price, from a base "
        "dividend of PKR 30.00 (EPS x payout of 60%).\n"
        "- If the cost of equity were 15.00%, the DCF base case would be PKR 170.00.\n"
        "Confidence: Medium, because the cash flow is [3p]."
    )
    assert check(answer) == []


def test_rounding_to_fewer_places_is_found_but_a_different_figure_is_not() -> None:
    assert check("A P/E of about 5.5x, and a DCF about 50% below the price.") == []
    assert check("A P/E of 5.6x.") == [("5.6x", FigureIssue.UNSUPPORTED)]


def test_billions_are_compared_in_millions() -> None:
    assert check("Free cash flow was PKR 1.0bn in FY2025.") == []
    assert check("Free cash flow was PKR 1.1bn in FY2025.") == [("1.1bn", FigureIssue.UNSUPPORTED)]


def test_small_percentages_and_multiples_are_checked() -> None:
    # Whole numbers with a unit are figures, however small.
    assert check("SYNTH trades at 7x earnings, with 9% growth.") == [
        ("7x", FigureIssue.UNSUPPORTED),
        ("9%", FigureIssue.UNSUPPORTED),
    ]
    assert check("Growth is 8% for 5 years.") == []


def test_labels_dates_and_counts_are_not_checked() -> None:
    answer = (
        "In FY2026 Q3 and FY2026 9M, as of 2026-11-13, it paid in 5 of 5 years, over 3 quarters."
    )
    assert check(answer) == []


def test_a_figure_attached_to_another_metric_is_reported() -> None:
    found = only("Price to book is 5.50x.")

    assert found.issue is FigureIssue.WRONG_METRIC
    assert found.expected == (
        "SYNTH, P/E (trailing twelve months), 12 months to 2026-03-31: 5.50x",
    )
    assert "not the price to book" in found.message


def test_a_figure_written_in_another_unit_is_reported() -> None:
    found = only("The P/E is 5.50%.")

    assert found.issue is FigureIssue.WRONG_METRIC
    assert "written as a percentage" in found.message


def test_a_figure_for_another_period_is_reported() -> None:
    assert check("The trailing P/E of 5.50x is for FY2025.") == [
        ("5.50x", FigureIssue.WRONG_PERIOD)
    ]
    assert check("The trailing P/E of 5.50x is for FY2026, to 2026-03-31.") == []


def test_a_peer_figure_given_to_the_company_is_reported() -> None:
    assert check("SYNTH's P/E is 9.90x.") == [("9.90x", FigureIssue.WRONG_COMPANY)]
    assert check("PEER1's P/E is 9.90x.") == []


def test_a_value_of_the_other_model_is_reported() -> None:
    found = only("The DCF base case is PKR 360.00.")

    assert found.issue is FigureIssue.WRONG_MODEL
    assert found.expected == (
        "SYNTH, Dividend discount value per share, base case, 12 months to 2026-03-31: PKR 360.00",
    )


def test_a_value_of_another_case_is_reported() -> None:
    assert check("The bear case dividend discount value is PKR 360.00.") == [
        ("360.00", FigureIssue.WRONG_SCENARIO)
    ]


def test_a_value_on_the_wrong_side_of_the_price_is_reported() -> None:
    assert check("The dividend discount base case is 20.00% below the price.") == [
        ("20.00%", FigureIssue.REVERSED_DIRECTION)
    ]
    assert check("The DCF offers 50.00% upside.") == [("50.00%", FigureIssue.REVERSED_DIRECTION)]
    # A figure that is no gap to the price at all (19% is the bear case's cost of equity).
    assert check("SYNTH has 19% upside.") == [("19%", FigureIssue.WRONG_METRIC)]


def test_a_sensitivity_cell_given_as_the_value_is_reported() -> None:
    found = only("The DCF base case is PKR 170.00.")

    assert found.issue is FigureIssue.WRONG_METRIC
    assert "sensitivity table" in found.message
    assert check("At a cost of equity of 15.00% the DCF base case would be PKR 170.00.") == []


def test_figures_from_the_question_are_reported_apart() -> None:
    checks = check_figures("A fair value of PKR 420 is not in the facts.", SHEET, "Is 420 fair?")

    assert [(c.figure, c.issue) for c in checks] == [("420", FigureIssue.FROM_QUESTION)]
    assert unsupported_figures(checks) == []


def test_figures_the_model_worked_out_are_reported_once_each() -> None:
    checks = check_figures(
        "The average of the two models is PKR 255.00, or 14.00% below; again, PKR 255.00.", SHEET
    )

    assert [(c.figure, c.issue) for c in checks] == [
        ("255.00", FigureIssue.UNSUPPORTED),
        ("14.00%", FigureIssue.UNSUPPORTED),
    ]
    assert "looks worked out by the model" in checks[0].message
    # The field the API has always returned lists the numbers alone.
    assert unsupported_figures(checks) == ["255.00", "14.00"]


def test_context_carried_through_a_sentence_narrows_but_is_not_reported() -> None:
    # The second figure takes PEER1 and "P/E" from the first: neither is said beside it.
    assert check("PEER1's P/E is 9.90x, against 5.50x.") == []
    assert check("The bear case DCF is PKR 120.00 and the base PKR 150.00.") == []


def test_numbers_in_the_sheet_text_are_found_even_when_not_indexed() -> None:
    # 18.85% is in the run's free-text note only.
    assert check("The note mentions a cost of equity of 18.85%.") == []


def test_negative_amounts_match_by_size() -> None:
    assert check("Capital expenditure was PKR 500.0m in FY2025.") == []
    assert check("Capital expenditure was -500.0m.") == []


def test_a_growth_rate_called_a_margin_is_reported() -> None:
    """hermes3's EFERT answer (docs/progress.md) called gross-profit growth "gross margin"."""
    growth = BriefMetric(
        key="gross_profit_growth_qoq",
        name="Gross profit growth (vs preceding quarter)",
        category=Category.GROWTH,
        unit=MetricUnit.RATIO,
        period_type=PeriodType.QUARTER,
        period_start=None,
        period_end=date(2026, 9, 30),
        period_label="FY2027 Q1",
        value=Decimal("1.4884"),
        provisional=False,
    )
    margin = growth.model_copy(
        update={"key": "gross_margin", "name": "Gross margin", "value": Decimal("0.4047")}
    )
    metrics = BriefMetrics(
        run_id=uuid.uuid4(),
        calculation_version="calc-0.2.0",
        created_at=datetime(2026, 11, 30, tzinfo=UTC),
        latest_is_current=True,
        items=[growth, margin],
    )
    sheet = grounded_fact_sheet(with_models(metrics=metrics))

    (found,) = check_figures("Gross margin increased by 148.84% in FY2027 Q1.", sheet)
    assert found.issue is FigureIssue.WRONG_METRIC
    assert "Gross profit growth (vs preceding quarter)" in found.message
    assert check_figures("Gross margin was 40.47% and gross profit grew 148.84%.", sheet) == []


def test_statement_figures_are_checked_for_their_line_and_year() -> None:
    statement = cash_flow(
        Frequency.ANNUAL,
        [
            column("FY2026", date(2026, 6, 30), PeriodType.ANNUAL),
            column("FY2025", date(2025, 6, 30), PeriodType.ANNUAL),
        ],
        ["160", "40"],
    )
    sheet = grounded_fact_sheet(with_models(statements=[statement]))

    assert check_figures("Operating cash flow was PKR 160.0m in FY2026.", sheet) == []
    assert [c.issue for c in check_figures("Revenue was PKR 160.0m in FY2026.", sheet)] == [
        FigureIssue.WRONG_METRIC
    ]
    assert [
        c.issue for c in check_figures("Operating cash flow was PKR 160.0m in FY2025.", sheet)
    ] == [FigureIssue.WRONG_PERIOD]


BASES_SHEET: FactSheet = grounded_fact_sheet(with_bases())


def test_an_alternative_base_given_as_the_dcf_value_is_reported() -> None:
    (found,) = check_figures("The DCF base case is PKR 111.25 per share.", BASES_SHEET)
    assert found.issue is FigureIssue.WRONG_MODEL
    assert "alternative free cash flow base" in found.message
    # Named as the alternative it is, it is fine; so is the primary's value.
    assert (
        check_figures(
            "On the trailing twelve months base the DCF base case is PKR 111.25 per share, "
            "for comparison only.",
            BASES_SHEET,
        )
        == []
    )
    assert check_figures("The DCF base case is PKR 150.00 per share.", BASES_SHEET) == []


def test_an_alternative_base_called_another_base_is_reported() -> None:
    (found,) = check_figures(
        "On the three-year average, the DCF base case would be PKR 111.25.", BASES_SHEET
    )
    assert found.issue is FigureIssue.WRONG_MODEL
    assert "is not on the three-year average free cash flow base" in found.message
