"""Imports every ORM model so ``Base.metadata`` is complete (used by Alembic)."""

from finura.calculations.models import CalculationRun, MetricValue
from finura.companies.models import Company, CompanyAlias, Sector
from finura.db.base import Base
from finura.dividends.models import DividendEvent
from finura.evidence.models import SourceDocument
from finura.financials.models import FactVerificationEvent, FinancialFact
from finura.ingestion.models import (
    CandidateFact,
    CandidateReviewEvent,
    DocumentPage,
    IngestionJob,
    ReviewBatch,
    ReviewBatchItem,
)
from finura.market.models import MarketPrice
from finura.observations.models import ExternalObservation
from finura.research.models import ResearchRun
from finura.sources.models import Source
from finura.valuation.models import ValuationModelRun, ValuationRun

__all__ = [
    "Base",
    "CalculationRun",
    "CandidateFact",
    "CandidateReviewEvent",
    "Company",
    "CompanyAlias",
    "DividendEvent",
    "DocumentPage",
    "ExternalObservation",
    "FactVerificationEvent",
    "FinancialFact",
    "IngestionJob",
    "MarketPrice",
    "MetricValue",
    "ResearchRun",
    "ReviewBatch",
    "ReviewBatchItem",
    "Sector",
    "Source",
    "SourceDocument",
    "ValuationModelRun",
    "ValuationRun",
]
