"""The unsupported-figure checker on synthetic text."""

from finura.chat.checker import unsupported_figures

FACTS = """Revenue: FY2025 483,807.6 [3p]; FY2024 411,254.4 [3p]
- Net margin (FY2026 Q3): 19.98%
- P/E (trailing twelve months): 9.54x
- Paid in 5 of 5 fiscal years
Share price: PKR 569.12 (close of 2026-11-13)"""


def test_figures_copied_from_the_facts_are_supported() -> None:
    answer = "Revenue was PKR 483,807.6m in FY2025, against 411,254.4m in FY2024; P/E 9.54x."
    assert unsupported_figures(answer, FACTS) == []


def test_rounding_to_fewer_places_is_supported_but_a_different_figure_is_not() -> None:
    assert unsupported_figures("A net margin of about 20% (19.98%).", FACTS) == []
    assert unsupported_figures("A net margin of 19.9%.", FACTS) == ["19.9"]


def test_billions_are_compared_in_millions() -> None:
    assert unsupported_figures("Revenue reached PKR 483.8 billion.", FACTS) == []
    assert unsupported_figures("Revenue reached PKR 483.9bn.", FACTS) == ["483.9bn"]


def test_figures_the_model_worked_out_are_reported_once_each() -> None:
    answer = "Revenue grew by 72,553.2m, or 17.64%; again, 72,553.2m more."
    assert unsupported_figures(answer, FACTS) == ["72,553.2", "17.64"]


def test_labels_dates_and_small_counts_are_not_checked() -> None:
    answer = "In FY2026 Q3, as of 2026-11-13, it paid in 5 of 5 years, over 3 quarters."
    assert unsupported_figures(answer, FACTS) == []


def test_a_figure_from_the_question_is_supported() -> None:
    question = "Is a P/E of 15 high?"
    assert unsupported_figures("A P/E of 15 would be above 9.54x.", FACTS, question) == []


def test_negative_amounts_match_by_size() -> None:
    assert unsupported_figures("Free cash flow was negative, -1,476.0m.", "PKR -1,476.0m") == []
