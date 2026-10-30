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


SECTORS: tuple[SectorSeed, ...] = (
    SectorSeed(code="FERTILIZER", name="Fertilizer"),
    SectorSeed(code="OIL_GAS_EXPLORATION", name="Oil & Gas Exploration Companies"),
)

_VERIFIED_2026_10_29 = datetime(2026, 10, 29, tzinfo=UTC)
_VERIFIED_2026_10_30 = datetime(2026, 10, 30, tzinfo=UTC)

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
    CompanySeed(
        symbol="OGDC",
        name="Oil & Gas Development Company Limited",
        sector_code="OIL_GAS_EXPLORATION",
        fiscal_year_end_month=6,
        reporting_currency="PKR",
        website="http://www.ogdcl.com",
        identity_source_url="https://dps.psx.com.pk/company/OGDC",
        verified_at=_VERIFIED_2026_10_30,
        aliases=(
            "oil and gas development company",
            "oil and gas development company limited",
            "ogdcl",
        ),
    ),
    CompanySeed(
        symbol="MARI",
        name="Mari Energies Limited",
        sector_code="OIL_GAS_EXPLORATION",
        fiscal_year_end_month=6,
        reporting_currency="PKR",
        website="http://www.marienergies.com.pk",
        identity_source_url="https://dps.psx.com.pk/company/MARI",
        verified_at=_VERIFIED_2026_10_30,
        aliases=("mari energies", "mari energies limited"),
    ),
    CompanySeed(
        symbol="PPL",
        name="Pakistan Petroleum Limited",
        sector_code="OIL_GAS_EXPLORATION",
        fiscal_year_end_month=6,
        reporting_currency="PKR",
        website="http://www.ppl.com.pk",
        identity_source_url="https://dps.psx.com.pk/company/PPL",
        verified_at=_VERIFIED_2026_10_30,
        aliases=("pakistan petroleum", "pakistan petroleum limited"),
    ),
)
