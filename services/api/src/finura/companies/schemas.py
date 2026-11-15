import uuid
from decimal import Decimal
from enum import StrEnum

from pydantic import AwareDatetime, BaseModel, ConfigDict

from finura.companies.models import IdentityVerificationStatus, ListingStatus


class SectorRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    code: str
    name: str


class CompanyRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    symbol: str
    name: str
    sector: SectorRead
    listing_status: ListingStatus
    fiscal_year_end_month: int
    reporting_currency: str
    website: str | None
    face_value: Decimal | None
    identity_status: IdentityVerificationStatus
    identity_source_url: str | None
    identity_verified_at: AwareDatetime | None


class CompanyPage(BaseModel):
    items: list[CompanyRead]
    total: int
    limit: int
    offset: int


class ResolutionStatus(StrEnum):
    RESOLVED = "resolved"
    CANDIDATES = "candidates"
    NOT_FOUND = "not_found"


class MatchType(StrEnum):
    SYMBOL = "symbol"
    ALIAS = "alias"
    NAME = "name"


class CompanyResolution(BaseModel):
    """Outcome of resolving free text to a company.

    Only exact symbol, alias or name matches are ``resolved``. Partial matches
    are returned as ``candidates`` for the user (or orchestrator) to confirm,
    because silently picking a similarly named company would analyze the wrong
    business.
    """

    query: str
    status: ResolutionStatus
    match_type: MatchType | None
    company: CompanyRead | None
    candidates: list[CompanyRead]
