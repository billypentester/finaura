"""A MOCKED third-party source serving SYNTHETIC figures.

Observation, statement and brief tests need a vendor, not any vendor's page
format (each adapter's parsing is tested on its own). The registered
``test_fixture`` source serves the values a test hands it.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy.orm import Session

from finura.core.config import Settings
from finura.financials.enums import FactUnit
from finura.observations import service
from finura.observations.types import PeriodKind, ReportedValue, SourcePage

SOURCE_CODE = "test_fixture"
MILLION = Decimal(1_000_000)


def reported(
    concept: str | None,
    value: int | Decimal,
    *,
    fiscal_year: int = 2025,
    fiscal_period: str = "Q3",
    kind: PeriodKind = PeriodKind.DURATION,
    precision: Decimal = MILLION,
    field: str | None = None,
    note: str | None = None,
) -> ReportedValue:
    return ReportedValue(
        field=field or f"synthetic.{concept}",
        label=concept or "unmapped",
        concept=concept,
        kind=kind,
        fiscal_year=fiscal_year,
        fiscal_period=fiscal_period,
        value=Decimal(value),
        unit=FactUnit.MONETARY,
        precision=precision,
        note=note,
    )


def fetcher(values: list[ReportedValue]) -> service.Fetcher:
    """A fetcher serving ``values`` (the list is read at each fetch, so tests can change it)."""

    def fetch(symbol: str, settings: Settings, transport: object = None) -> SourcePage:
        return SourcePage(
            source_code=SOURCE_CODE,
            symbol=symbol,
            url=f"https://vendor.invalid/{symbol}",
            retrieved_at=datetime.now(UTC),
            values=tuple(values),
        )

    return fetch


@contextmanager
def serving(values: list[ReportedValue]) -> Iterator[None]:
    service.FETCHERS[SOURCE_CODE] = fetcher(values)
    try:
        yield
    finally:
        del service.FETCHERS[SOURCE_CODE]


def refresh(
    session: Session, settings: Settings, values: list[ReportedValue], *, actor: str = "test"
) -> service.RefreshSummary:
    with serving(values):
        return service.refresh_observations(
            session, "SYNTH", SOURCE_CODE, settings=settings, actor=actor
        )
