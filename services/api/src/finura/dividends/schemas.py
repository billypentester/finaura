import uuid
from dataclasses import asdict
from datetime import date
from decimal import Decimal
from typing import Any

from pydantic import AwareDatetime, BaseModel

from finura.calculations.service import input_json
from finura.dividends.analysis import ANALYSIS_VERSION, Attribution
from finura.dividends.quality import DividendIssue, is_year_only
from finura.dividends.service import CURRENCY, SOURCE_CODE, AnalysisResult, AssessedDividend
from finura.financials.enums import StatementScope


class DividendRead(BaseModel):
    ex_date: date | None
    """Null when the source's date is a year-only placeholder (see ``year``)."""
    year: int
    dividend_per_share: Decimal
    face_value: Decimal
    payout_percent: Decimal
    currency: str
    issues: list[DividendIssue]
    source_reference: str
    retrieved_at: AwareDatetime

    @classmethod
    def from_assessed(cls, assessed: AssessedDividend) -> "DividendRead":
        event = assessed.event
        return cls(
            ex_date=None if is_year_only(event.ex_date) else event.ex_date,
            year=event.ex_date.year,
            dividend_per_share=event.dividend_per_share,
            face_value=event.face_value,
            payout_percent=event.payout_percent,
            currency=event.currency,
            issues=list(assessed.issues),
            source_reference=event.source_reference,
            retrieved_at=event.retrieved_at,
        )


class DividendList(BaseModel):
    symbol: str
    source: str
    attribution: str | None
    third_party: bool
    """Always true for now: no dividend is a verified fact yet."""
    items: list[DividendRead]
    """Newest ex-date first."""


class DividendRevisionRead(BaseModel):
    reference: str
    ex_date: date
    stored: Decimal
    reported: Decimal


class DividendRefreshRead(BaseModel):
    symbol: str
    retrieved_at: AwareDatetime
    received: int
    inserted: int
    unchanged: int
    revisions: list[DividendRevisionRead]
    """Stored events the source now reports differently; not applied."""
    no_longer_listed: int


class AnalysisDividendRead(BaseModel):
    event_id: uuid.UUID
    ex_date: date
    dividend_per_share: Decimal


class DividendYearRead(BaseModel):
    fiscal_year: str
    period_start: date
    period_end: date
    attribution: Attribution
    dividends: list[AnalysisDividendRead]
    dividend_per_share: Decimal | None
    """As declared, on the share count of the time; null when unmatched."""
    source_total_per_share: Decimal | None
    """scstrade's cash dividend for the year (percentage of face value, as rupees)."""
    bonus_percent: Decimal | None
    right_percent: Decimal | None
    adjustment_factor: Decimal
    """Bonus issues since: per-share figures are divided by this."""
    dividend_per_share_adjusted: Decimal | None
    eps: dict[str, Any] | None
    """The annual EPS used, with its provenance (as a calculation input)."""
    eps_adjusted: Decimal | None
    payout_ratio: Decimal | None
    dividend_cover: Decimal | None
    notes: list[str]
    """Why a figure is missing, and warnings."""
    distribution_observation_ids: list[uuid.UUID]


class DividendSummaryRead(BaseModel):
    latest_fiscal_year: str | None
    dividend_yield: Decimal | None
    dividend_yield_reason: str | None
    years_covered: int
    years_matched: int
    years_paid: int
    consecutive_years: int
    cuts: int
    growth_rate: Decimal | None
    growth_from: str | None
    growth_to: str | None
    growth_reason: str | None


class DividendAnalysisRead(BaseModel):
    symbol: str
    statement_scope: StatementScope
    """The scope whose EPS the payout and cover use."""
    analysis_version: str
    face_value: Decimal
    currency: str
    price: Decimal | None
    price_date: date | None
    dividend_source: str
    distribution_source: str
    provisional: bool
    """Always true: dividends and distributions are third-party figures."""
    years: list[DividendYearRead]
    summary: DividendSummaryRead

    @classmethod
    def from_result(cls, scope: StatementScope, result: AnalysisResult) -> "DividendAnalysisRead":
        return cls(
            symbol=result.symbol,
            statement_scope=scope,
            analysis_version=ANALYSIS_VERSION,
            face_value=result.face_value,
            currency=CURRENCY,
            price=result.price.price if result.price else None,
            price_date=result.price.trade_date if result.price else None,
            dividend_source=SOURCE_CODE,
            distribution_source=result.distribution_source,
            provisional=True,
            years=[
                DividendYearRead(
                    fiscal_year=y.year.label,
                    period_start=y.year.start,
                    period_end=y.year.end,
                    attribution=y.attribution,
                    dividends=[
                        AnalysisDividendRead(
                            event_id=d.event_id,
                            ex_date=d.ex_date,
                            dividend_per_share=d.dividend_per_share,
                        )
                        for d in y.dividends
                    ],
                    dividend_per_share=y.dividend_per_share,
                    source_total_per_share=y.source_total_per_share,
                    bonus_percent=y.bonus_percent,
                    right_percent=y.right_percent,
                    adjustment_factor=y.adjustment_factor,
                    dividend_per_share_adjusted=y.dividend_per_share_adjusted,
                    eps=input_json(y.eps) if y.eps else None,
                    eps_adjusted=y.eps_adjusted,
                    payout_ratio=y.payout_ratio,
                    dividend_cover=y.dividend_cover,
                    notes=list(y.reasons),
                    distribution_observation_ids=list(y.distribution_observation_ids),
                )
                for y in result.analysis.years
            ],
            summary=DividendSummaryRead.model_validate(asdict(result.analysis.summary)),
        )
