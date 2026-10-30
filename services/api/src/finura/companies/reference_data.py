"""Verified company identities.

Each entry was checked against the company's page on the PSX Data Portal on the
date recorded in ``verified_at``. Only identity facts are kept here (symbol,
name, sector, fiscal year end, website); no market data is cached.
"""

from dataclasses import dataclass
from datetime import UTC, datetime


@dataclass(frozen=True)
class SectorSeed:
    code: str
    name: str


@dataclass(frozen=True)
class CompanySeed:
    symbol: str
    name: str
    sector_code: str
    fiscal_year_end_month: int
    reporting_currency: str
    website: str
    identity_source_url: str
    verified_at: datetime
    aliases: tuple[str, ...]


SECTORS: tuple[SectorSeed, ...] = (SectorSeed(code="FERTILIZER", name="Fertilizer"),)

_VERIFIED_2026_10_29 = datetime(2026, 10, 29, tzinfo=UTC)

COMPANIES: tuple[CompanySeed, ...] = (
    CompanySeed(
        symbol="FFC",
        name="Fauji Fertilizer Company Limited",
        sector_code="FERTILIZER",
        fiscal_year_end_month=12,
        reporting_currency="PKR",
        website="https://www.ffc.com.pk",
        identity_source_url="https://dps.psx.com.pk/company/FFC",
        verified_at=_VERIFIED_2026_10_29,
        aliases=("fauji fertilizer company", "fauji fertilizer company limited"),
    ),
    CompanySeed(
        symbol="EFERT",
        name="Engro Fertilizers Limited",
        sector_code="FERTILIZER",
        fiscal_year_end_month=12,
        reporting_currency="PKR",
        website="https://www.engrofertilizers.com",
        identity_source_url="https://dps.psx.com.pk/company/EFERT",
        verified_at=_VERIFIED_2026_10_29,
        aliases=("engro fertilizers", "engro fertilizers limited"),
    ),
)
