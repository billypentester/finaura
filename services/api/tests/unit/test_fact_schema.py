from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from finura.financials.enums import ExtractionMethod, FactUnit, PeriodType
from tests.factories import fact_payload


def test_valid_quarterly_fact_is_accepted() -> None:
    fact = fact_payload()
    assert fact.normalized_value == Decimal(1_234_567_000)
    assert fact.period_type is PeriodType.QUARTER


def test_float_values_are_rejected_to_protect_precision() -> None:
    with pytest.raises(ValidationError, match="not float"):
        fact_payload(normalized_value=0.1)


@pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity"])
def test_non_finite_values_are_rejected(value: str) -> None:
    with pytest.raises(ValidationError, match="finite"):
        fact_payload(normalized_value=value)


def test_decimal_strings_are_parsed_exactly() -> None:
    fact = fact_payload(normalized_value="0.1")
    assert fact.normalized_value == Decimal("0.1")


def test_instant_fact_must_not_have_period_start() -> None:
    with pytest.raises(ValidationError, match="instant facts must not have a period_start"):
        fact_payload(period_type=PeriodType.INSTANT)


def test_balance_sheet_instant_fact_is_accepted() -> None:
    fact = fact_payload(concept="total_assets", period_type=PeriodType.INSTANT, period_start=None)
    assert fact.period_start is None


def test_duration_fact_requires_period_start() -> None:
    with pytest.raises(ValidationError, match="require a period_start"):
        fact_payload(period_start=None)


def test_period_start_must_precede_end() -> None:
    with pytest.raises(ValidationError, match="before period_end"):
        fact_payload(period_start=date(2025, 3, 31), period_end=date(2025, 1, 1))


def test_cumulative_nine_months_cannot_be_labelled_a_quarter() -> None:
    # Labelling a 9M year-to-date figure as a quarter is how results get double-counted.
    with pytest.raises(ValidationError, match="quarter period must span"):
        fact_payload(period_start=date(2025, 1, 1), period_end=date(2025, 9, 30))


def test_nine_month_year_to_date_is_accepted() -> None:
    fact = fact_payload(
        period_type=PeriodType.YEAR_TO_DATE,
        period_start=date(2025, 1, 1),
        period_end=date(2025, 9, 30),
    )
    assert fact.period_type is PeriodType.YEAR_TO_DATE


def test_quarter_cannot_be_labelled_year_to_date() -> None:
    with pytest.raises(ValidationError, match="year_to_date period must span"):
        fact_payload(period_type=PeriodType.YEAR_TO_DATE)


def test_full_year_is_accepted_including_leap_year() -> None:
    fact = fact_payload(
        period_type=PeriodType.ANNUAL,
        period_start=date(2024, 1, 1),
        period_end=date(2024, 12, 31),
    )
    assert fact.period_type is PeriodType.ANNUAL


def test_half_year_cannot_be_labelled_annual() -> None:
    with pytest.raises(ValidationError, match="annual period must span"):
        fact_payload(
            period_type=PeriodType.ANNUAL,
            period_start=date(2025, 1, 1),
            period_end=date(2025, 6, 30),
        )


def test_monetary_fact_requires_currency() -> None:
    with pytest.raises(ValidationError, match="requires a currency"):
        fact_payload(currency=None)


def test_share_count_must_not_have_currency() -> None:
    with pytest.raises(ValidationError, match="must not have a currency"):
        fact_payload(concept="shares_outstanding", unit=FactUnit.SHARES)


def test_per_share_fact_requires_currency() -> None:
    with pytest.raises(ValidationError, match="requires a currency"):
        fact_payload(concept="eps_basic", unit=FactUnit.MONETARY_PER_SHARE, currency=None)


@pytest.mark.parametrize("currency", ["pkr", "PK", "PKRS"])
def test_currency_must_be_iso_code(currency: str) -> None:
    with pytest.raises(ValidationError):
        fact_payload(currency=currency)


def test_ocr_fact_requires_confidence() -> None:
    with pytest.raises(ValidationError, match="extraction_confidence"):
        fact_payload(extraction_method=ExtractionMethod.OCR)


def test_ocr_fact_with_confidence_is_accepted() -> None:
    fact = fact_payload(extraction_method=ExtractionMethod.OCR, extraction_confidence="0.92")
    assert fact.extraction_confidence == Decimal("0.92")


@pytest.mark.parametrize("confidence", ["-0.01", "1.01"])
def test_confidence_must_be_a_probability(confidence: str) -> None:
    with pytest.raises(ValidationError):
        fact_payload(extraction_confidence=confidence)


@pytest.mark.parametrize("scale", ["0", "-1000"])
def test_original_scale_must_be_positive(scale: str) -> None:
    with pytest.raises(ValidationError):
        fact_payload(original_scale=scale)


@pytest.mark.parametrize("concept", ["Revenue", "1revenue", "revenue-net", "revenue..net", ""])
def test_concept_key_format_is_enforced(concept: str) -> None:
    with pytest.raises(ValidationError):
        fact_payload(concept=concept)


def test_dotted_concept_key_is_accepted() -> None:
    assert fact_payload(concept="fertilizer.urea_sales_volume").concept.startswith("fertilizer.")


def test_blank_original_value_is_rejected() -> None:
    with pytest.raises(ValidationError):
        fact_payload(original_value="   ")


def test_page_number_must_be_positive() -> None:
    with pytest.raises(ValidationError):
        fact_payload(page_number=0)
