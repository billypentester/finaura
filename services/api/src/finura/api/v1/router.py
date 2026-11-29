from fastapi import APIRouter, status

from finura.api.errors import ErrorResponse
from finura.api.v1 import (
    briefs,
    calculations,
    chat,
    companies,
    dividends,
    documents,
    facts,
    health,
    ingestion,
    observations,
    prices,
    reports,
    review_batches,
    valuation,
)

# Declaring 422 here replaces FastAPI's default validation-error schema, which
# the custom handler in api/errors.py no longer returns.
api_router = APIRouter(
    prefix="/api/v1",
    responses={status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ErrorResponse}},
)
api_router.include_router(health.router)
api_router.include_router(companies.router)
api_router.include_router(facts.router)
api_router.include_router(documents.router)
api_router.include_router(ingestion.router)
api_router.include_router(review_batches.router)
api_router.include_router(calculations.router)
api_router.include_router(valuation.router)
api_router.include_router(valuation.models_router)
api_router.include_router(prices.router)
api_router.include_router(dividends.router)
api_router.include_router(observations.router)
api_router.include_router(reports.router)
api_router.include_router(briefs.router)
api_router.include_router(chat.router)
