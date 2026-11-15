"""Idempotent loading of reference data (sectors, companies, sources)."""

import logging
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from finura.companies.models import (
    Company,
    CompanyAlias,
    IdentityVerificationStatus,
    ListingStatus,
    Sector,
)
from finura.companies.reference_data import COMPANIES, SECTORS
from finura.companies.service import normalize_alias
from finura.sources.models import Source
from finura.sources.reference_data import SOURCES

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SeedSummary:
    sectors: int
    companies: int
    sources: int


def seed_reference_data(session: Session) -> SeedSummary:
    for sector_seed in SECTORS:
        sector = session.get(Sector, sector_seed.code) or Sector(code=sector_seed.code)
        sector.name = sector_seed.name
        session.add(sector)
    session.flush()

    for company_seed in COMPANIES:
        company = session.scalar(select(Company).where(Company.symbol == company_seed.symbol))
        if company is None:
            # New listings start as listed; later status changes come from evidence.
            company = Company(symbol=company_seed.symbol, listing_status=ListingStatus.LISTED)
            session.add(company)
        company.name = company_seed.name
        company.sector_code = company_seed.sector_code
        company.fiscal_year_end_month = company_seed.fiscal_year_end_month
        company.reporting_currency = company_seed.reporting_currency
        company.website = company_seed.website
        company.face_value = company_seed.face_value
        company.identity_status = IdentityVerificationStatus.VERIFIED
        company.identity_source_url = company_seed.identity_source_url
        company.identity_verified_at = company_seed.verified_at

        existing_aliases = {alias.alias for alias in company.aliases}
        for alias in {normalize_alias(a) for a in company_seed.aliases} - existing_aliases:
            company.aliases.append(CompanyAlias(alias=alias))
    session.flush()

    for source_seed in SOURCES:
        source = session.scalar(select(Source).where(Source.code == source_seed.code))
        if source is None:
            source = Source(code=source_seed.code)
            session.add(source)
        source.name = source_seed.name
        source.provider = source_seed.provider
        source.category = source_seed.category
        source.access_method = source_seed.access_method
        source.access_policy = source_seed.access_policy
        source.base_url = source_seed.base_url
        source.terms_url = source_seed.terms_url
        source.terms_summary = source_seed.terms_summary
        source.attribution = source_seed.attribution
        source.supported_data_types = list(source_seed.supported_data_types)
    session.flush()

    summary = SeedSummary(sectors=len(SECTORS), companies=len(COMPANIES), sources=len(SOURCES))
    logger.info("reference data seeded", extra={"summary": summary.__dict__})
    return summary
