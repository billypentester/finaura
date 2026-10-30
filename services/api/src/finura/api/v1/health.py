import logging
from enum import StrEnum

from fastapi import APIRouter, Response, status
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from finura import __version__
from finura.api.deps import SessionDep

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/health", tags=["health"])


class HealthState(StrEnum):
    OK = "ok"
    UNAVAILABLE = "unavailable"


class LivenessResponse(BaseModel):
    status: HealthState
    version: str


class ReadinessResponse(BaseModel):
    status: HealthState
    database: HealthState


@router.get("", response_model=LivenessResponse)
def liveness() -> LivenessResponse:
    """The process is up. Does not touch dependencies."""
    return LivenessResponse(status=HealthState.OK, version=__version__)


@router.get(
    "/ready",
    response_model=ReadinessResponse,
    responses={status.HTTP_503_SERVICE_UNAVAILABLE: {"model": ReadinessResponse}},
)
def readiness(session: SessionDep, response: Response) -> ReadinessResponse:
    """The service can reach its database."""
    try:
        session.execute(text("SELECT 1"))
    except SQLAlchemyError:
        logger.warning("readiness check: database unavailable", exc_info=True)
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return ReadinessResponse(status=HealthState.UNAVAILABLE, database=HealthState.UNAVAILABLE)
    return ReadinessResponse(status=HealthState.OK, database=HealthState.OK)
