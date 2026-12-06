"""Operational commands: ``python -m finura.cli <command>``.

The CLI runs with direct database access and is trusted like an operator;
its actions are recorded with the actor ``cli:<os user>``.
"""

import argparse
import getpass
import json
import sys
import uuid
from collections.abc import Callable
from datetime import date
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select

from finura import cli_reports, cli_review
from finura.calculations import service as calculation_service
from finura.calculations.definitions import MetricUnit
from finura.calculations.engine import MetricStatus
from finura.core.config import Settings, get_settings
from finura.core.errors import FinuraError
from finura.core.logging import configure_logging
from finura.db.base import utc_now
from finura.db.seed import seed_reference_data
from finura.db.session import session_scope
from finura.dividends import service as dividend_service
from finura.dividends.quality import assess
from finura.evidence.models import DocumentType
from finura.financials.enums import StatementScope
from finura.ingestion import service
from finura.ingestion.models import CandidateFact, CandidateStatus
from finura.market import service as market_service
from finura.observations import service as observation_service
from finura.reports.market_database import company_dividend_events
from finura.sources import sarmaaya
from finura.valuation import service as valuation_service
from finura.valuation.schemas import ValuationModelRunCreate


def _actor() -> str:
    return f"cli:{getpass.getuser()}"


def _seed(_: argparse.Namespace, settings: Settings) -> int:
    with session_scope() as session:
        summary = seed_reference_data(session)
    print(json.dumps(summary.__dict__))
    return 0


def _openapi(_: argparse.Namespace, settings: Settings) -> int:
    # Imported lazily: building the app is only needed for schema export.
    from finura.main import create_app  # noqa: PLC0415

    print(json.dumps(create_app(settings).openapi(), indent=2, sort_keys=True))
    return 0


def _recover_jobs(_: argparse.Namespace, settings: Settings) -> int:
    with session_scope() as session:
        count = service.fail_interrupted_jobs(session)
    print(json.dumps({"interrupted_jobs_failed": count}))
    return 0


def _ingest(args: argparse.Namespace, settings: Settings) -> int:
    if args.ocr:
        settings = settings.model_copy(update={"ocr_enabled": True})
    path: Path = args.file
    store = service.document_store(settings)
    staged = store.copy_in(path, max_bytes=settings.max_upload_bytes)
    with session_scope() as session:
        document = service.register_document(
            session,
            store,
            staged,
            service.DocumentRegistration(
                company_symbol=args.company,
                document_type=DocumentType(args.type),
                title=args.title,
                original_filename=path.name,
                source_url=args.source_url,
                publication_date=args.published,
                reporting_period_end=args.period_end,
                usage_restrictions=args.usage,
            ),
            actor=_actor(),
            settings=settings,
        )
        job = service.create_job(session, document.id, actor=_actor(), settings=settings)
        document_id, job_id = document.id, job.id
    print(f"registered document {document_id}; running job {job_id} ...", file=sys.stderr)
    return _run_and_report(document_id, job_id, settings)


def _extract(args: argparse.Namespace, settings: Settings) -> int:
    if args.ocr:
        settings = settings.model_copy(update={"ocr_enabled": True})
    with session_scope() as session:
        job = service.create_job(
            session, args.document, actor=_actor(), settings=settings, reextract=args.reextract
        )
        job_id = job.id
    print(f"running job {job_id} for document {args.document} ...", file=sys.stderr)
    return _run_and_report(args.document, job_id, settings)


def _run_and_report(document_id: uuid.UUID, job_id: uuid.UUID, settings: Settings) -> int:
    service.run_job(session_scope, job_id, settings=settings)
    with session_scope() as session:
        job = service.get_job(session, job_id)
        counts = service.candidate_counts(session, job_id)
        print(
            json.dumps(
                {
                    "document_id": str(document_id),
                    "job_id": str(job_id),
                    "status": job.status.value,
                    "error": job.error_message,
                    "pages": job.page_count,
                    "candidates": {status.value: n for status, n in counts.items()},
                    "warnings": job.warnings,
                    "reconciliations": job.reconciliations,
                },
                indent=2,
            )
        )
    return 0 if job.error_code is None else 1


def _candidates(args: argparse.Namespace, settings: Settings) -> int:
    with session_scope() as session:
        statement = select(CandidateFact).where(CandidateFact.job_id == args.job)
        if args.status:
            statement = statement.where(CandidateFact.status == CandidateStatus(args.status))
        rows = session.scalars(
            statement.order_by(CandidateFact.page_number, CandidateFact.created_at)
        ).all()
        for row in rows:
            period = (
                f"{row.period_type.value if row.period_type else '?'} "
                f"{row.period_start or ''}..{row.period_end or '?'}"
            )
            issues = ",".join(sorted({i["code"] for i in row.issues})) or "-"
            print(
                f"{row.id}  {row.status.value:<14} p{row.page_number or '?':<3} "
                f"{(row.concept or '(unmapped)')[:34]:<34} {period:<34} "
                f"{row.original_value:>14} -> {row.normalized_value!s:<16} "
                f"{row.statement_scope.value if row.statement_scope else '?':<14} "
                f"[{issues}]  '{row.original_label[:40]}'"
            )
    return 0


def _format_metric(value: Decimal, unit: MetricUnit, currency: str | None) -> str:
    if unit is MetricUnit.RATIO:
        return f"{value * 100:,.2f}%"
    if unit is MetricUnit.TIMES:
        return f"{value:,.2f}x"
    return f"{currency or ''} {value:,.0f}".strip()


def _metrics(args: argparse.Namespace, settings: Settings) -> int:
    with session_scope() as session:
        run, created = calculation_service.run_calculations(
            session,
            company_symbol=args.company,
            scope=StatementScope(args.scope),
            actor=_actor(),
        )
        print(
            f"calculation run {run.id} ({'new' if created else 'unchanged inputs, stored run'}): "
            f"{run.fact_count} verified facts, {run.computed_count} computed, "
            f"{run.blocked_count} blocked, version {run.calculation_version}"
        )
        print()
        for value in run.values:
            if value.status is not MetricStatus.COMPUTED or value.value is None:
                continue
            period = (
                f"{value.period_type.value if value.period_type else ''} "
                f"{value.period_start or ''}..{value.period_end}"
            ).replace("instant ..", "at ")
            print(
                f"  {value.name[:52]:<52} {period:<34} "
                f"{_format_metric(value.value, value.unit, value.currency):>22}"
            )
        if args.all:
            print()
            for value in run.values:
                if value.status is not MetricStatus.COMPUTED:
                    print(f"  {value.status.value:<14} {value.metric_key:<44} {value.reason}")
    return 0


def _valuation(args: argparse.Namespace, settings: Settings) -> int:
    with session_scope() as session:
        run, created = valuation_service.run_valuation(
            session, company_symbol=args.company, scope=StatementScope(args.scope), actor=_actor()
        )
        print(
            f"valuation run {run.id} ({'new' if created else 'unchanged inputs, stored run'}): "
            f"price {run.currency} {run.price} on {run.price_date} ({run.price_source}), "
            f"{run.computed_count} computed ({run.provisional_count} provisional), "
            f"{run.blocked_count} blocked, version {run.valuation_version}"
        )
        for result in run.results:
            name = f"{result['name']}{' (provisional)' if result['provisional'] else ''}"
            if result["value"] is None:
                print(f"  {name[:56]:<56} blocked: {result['reason']}")
                continue
            amount = _format_metric(
                Decimal(result["value"]), MetricUnit(result["unit"]), run.currency
            )
            print(f"  {name[:56]:<56} {amount:>22}  ({result['period_end'] or run.price_date})")
    return 0


def _assumptions_file(path: str) -> ValuationModelRunCreate | None:
    try:
        # parse_float=Decimal: rates stay exact ("0.18" and 0.18 both mean 18%).
        entered = json.loads(Path(path).read_text(), parse_float=Decimal)
        return ValuationModelRunCreate.model_validate(entered)
    except (OSError, ValueError) as exc:  # pydantic's ValidationError is a ValueError
        print(f"invalid assumptions file {path}: {exc}", file=sys.stderr)
        return None


def _valuation_models(args: argparse.Namespace, settings: Settings) -> int:
    scope = StatementScope(args.scope)
    with session_scope() as session:
        request: ValuationModelRunCreate
        if args.defaults:
            request = valuation_service.market_default_assumptions(
                session, company_symbol=args.company, scope=scope
            )
            print(request.note)
        else:
            found = _assumptions_file(args.assumptions)
            if found is None:
                return 2
            request = found
        run, created = valuation_service.run_valuation_models(
            session,
            company_symbol=args.company,
            scope=scope,
            request=request,
            actor=_actor(),
        )
        print(
            f"valuation model run {run.id} "
            f"({'new' if created else 'unchanged inputs, stored run'}): "
            f"price {run.currency} {run.price} on {run.price_date} ({run.price_source}), "
            f"{run.computed_count} computed ({run.provisional_count} provisional), "
            f"{run.blocked_count} blocked, version {run.model_version}"
        )
        for result in run.results:
            name = f"{result['name']}, {result['scenario']}"
            if base := result.get("fcf_base"):
                name += f", {base['name'].lower()}"
                name += "" if base["primary"] else " (alternative)"
            name += " (provisional)" if result["provisional"] else ""
            if result["value_per_share"] is None:
                print(f"  {name[:72]:<72} blocked: {result['reason']}")
                continue
            per_share = Decimal(result["value_per_share"])
            print(
                f"  {name[:72]:<72} {run.currency} {per_share:>12,.2f} a share  "
                f"({per_share / run.price - 1:+.1%} against the price)"
            )
        flags = {
            f["message"]: f["severity"]
            for result in run.results
            if (base := result.get("fcf_base"))
            for f in base["flags"]
        }
        for message, severity in flags.items():
            print(f"  check ({severity}): {message}")
    return 0


def _prices(args: argparse.Namespace, settings: Settings) -> int:
    if not args.save:
        # Any PSX symbol; nothing is stored.
        history = market_service.fetch(args.symbol, args.days, settings)
        today = sarmaaya.psx_today(history.retrieved_at)
        print(f"{history.symbol}: {len(history.rows)} days from {history.url} (not stored)")
        for row in history.rows:
            note = "" if row.trade_date < today else "  (today: may be intraday)"
            print(f"  {row.trade_date}  PKR {row.price:>12,}  volume {row.volume or 0:>12,}{note}")
        return 0
    with session_scope() as session:
        result = market_service.refresh_prices(
            session, args.symbol, args.days, settings=settings, actor=_actor()
        )
        print(
            f"{result.symbol}: received {result.received}, stored {result.inserted} new, "
            f"updated {result.updated_provisional} provisional, {result.unchanged} unchanged"
        )
        for revision in result.revisions:
            print(
                f"  REVISION NOT APPLIED {revision.trade_date}: stored {revision.stored}, "
                f"source now reports {revision.reported}"
            )
    return 0


def _dividends(args: argparse.Namespace, settings: Settings) -> int:
    symbol = args.symbol.upper()
    reported = company_dividend_events(settings, symbol)
    if not args.save:
        # Any PSX symbol; nothing is stored.
        print(f"{symbol}: {len(reported)} dividends in the market database (not stored)")
        for dividend, issues in zip(reported, assess(reported), strict=True):
            flags = f"  ({', '.join(issues)})" if issues else ""
            print(
                f"  {dividend.ex_date}  PKR {dividend.dividend_per_share:>9}  "
                f"{dividend.payout_percent:>7}% of {dividend.face_value}{flags}"
            )
        return 0
    with session_scope() as session:
        result = dividend_service.refresh_dividends(
            session, symbol, reported, retrieved_at=utc_now(), actor=_actor()
        )
        print(
            f"{result.symbol}: received {result.received}, stored {result.inserted} new, "
            f"{result.unchanged} unchanged, {result.no_longer_listed} no longer listed"
        )
        for revision in result.revisions:
            print(
                f"  REVISION NOT APPLIED {revision.ex_date} ({revision.reference}): "
                f"stored {revision.stored}, source now reports {revision.reported}"
            )
    return 0


def _observations(args: argparse.Namespace, settings: Settings) -> int:
    sources = sorted(observation_service.FETCHERS) if args.source == "all" else [args.source]
    for source in sources:
        if not args.save:
            page = observation_service.fetch(source, args.symbol, settings)
            mapped = [v for v in page.values if v.concept]
            print(
                f"{page.symbol} from {source}: {len(page.values)} values, {len(mapped)} mapped "
                f"({page.url}, not stored)"
            )
            for value in mapped[: args.limit]:
                print(
                    f"  FY{value.fiscal_year} {value.fiscal_period:<2}  {value.concept:<36} "
                    f"{value.value:>22,}  (precision {value.precision:,})"
                )
            continue
        with session_scope() as session:
            summary = observation_service.refresh_observations(
                session, args.symbol, source, settings=settings, actor=_actor()
            )
            print(
                f"{summary.symbol} from {source}: received {summary.received} "
                f"({summary.mapped} mapped), stored {summary.inserted} new, "
                f"updated {summary.updated}, {summary.unchanged} unchanged"
            )
            for item in summary.inconsistent:
                print(f"  NOT STORED (reported twice with different values): {item}")
    return 0


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="finura")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("seed", help="load verified reference data (idempotent)")
    commands.add_parser("openapi", help="print the OpenAPI schema")
    commands.add_parser("recover-jobs", help="fail jobs interrupted by a restart")

    ingest = commands.add_parser("ingest", help="register a local PDF and extract it")
    ingest.add_argument("--file", type=Path, required=True)
    ingest.add_argument("--company", required=True, help="PSX symbol, e.g. FFC")
    ingest.add_argument("--type", required=True, choices=[t.value for t in DocumentType])
    ingest.add_argument("--title", required=True)
    ingest.add_argument("--period-end", type=date.fromisoformat, help="YYYY-MM-DD, if known")
    ingest.add_argument("--published", type=date.fromisoformat, help="YYYY-MM-DD, if known")
    ingest.add_argument("--source-url", help="where the file was obtained, if known")
    ingest.add_argument("--usage", help="usage restrictions that apply to this copy")
    ingest.add_argument("--ocr", action="store_true", help="enable OCR for pages without text")

    extract = commands.add_parser("extract", help="extract an already registered document")
    extract.add_argument("--document", type=uuid.UUID, required=True)
    extract.add_argument(
        "--reextract",
        action="store_true",
        help="extract again; undecided candidates of earlier jobs are superseded",
    )
    extract.add_argument("--ocr", action="store_true", help="enable OCR for pages without text")

    cli_review.register(commands)
    cli_reports.register(commands)

    prices = commands.add_parser("prices", help="daily prices from the Sarmaaya API")
    prices.add_argument("--symbol", required=True, help="any PSX symbol, e.g. FFC")
    prices.add_argument("--days", type=int, default=7)
    prices.add_argument(
        "--save", action="store_true", help="store them (registered companies only)"
    )

    dividends = commands.add_parser(
        "dividends", help="dividend history from the owner's market database (third-party)"
    )
    dividends.add_argument("--symbol", required=True, help="any PSX symbol, e.g. FFC")
    dividends.add_argument(
        "--save", action="store_true", help="store them (registered companies only)"
    )

    observations = commands.add_parser(
        "observations",
        help=("third-party figures for cross-checking (scstrade, stockanalysis, pypsx)"),
    )
    observations.add_argument("--symbol", required=True, help="PSX symbol, e.g. FFC")
    observations.add_argument(
        "--source", default="all", choices=["all", *sorted(observation_service.FETCHERS)]
    )
    observations.add_argument("--save", action="store_true", help="store them (registered only)")
    observations.add_argument(
        "--limit", type=int, default=40, help="values to print without --save"
    )

    metrics = commands.add_parser("metrics", help="calculate metrics from verified facts")
    metrics.add_argument("--company", required=True, help="PSX symbol, e.g. FFC")
    metrics.add_argument("--scope", required=True, choices=[s.value for s in StatementScope])
    metrics.add_argument("--all", action="store_true", help="also list blocked metrics and why")

    valuation = commands.add_parser("valuation", help="value a company at its latest price")
    valuation.add_argument("--company", required=True, help="PSX symbol, e.g. FFC")
    valuation.add_argument("--scope", required=True, choices=[s.value for s in StatementScope])

    models = commands.add_parser(
        "valuation-models",
        help="discounted cash flow and dividend discount values with your assumptions",
    )
    models.add_argument("--company", required=True, help="PSX symbol, e.g. FFC")
    models.add_argument("--scope", required=True, choices=[s.value for s in StatementScope])
    chosen = models.add_mutually_exclusive_group(required=True)
    chosen.add_argument(
        "--assumptions",
        help="JSON file: forecast_years, scenarios.{bear,base,bull} with cost_of_equity, "
        "growth_rate, terminal_growth_rate and payout_ratio as fractions, and an optional note",
    )
    chosen.add_argument(
        "--defaults",
        action="store_true",
        help="the market-based defaults (valuation/defaults.py) with the company's own payout",
    )

    candidates = commands.add_parser("candidates", help="list a job's candidate facts")
    candidates.add_argument("--job", type=uuid.UUID, required=True)
    candidates.add_argument("--status", choices=[s.value for s in CandidateStatus])
    return parser


COMMANDS: dict[str, Callable[[argparse.Namespace, Settings], int]] = {
    "seed": _seed,
    "openapi": _openapi,
    "recover-jobs": _recover_jobs,
    "ingest": _ingest,
    "extract": _extract,
    "candidates": _candidates,
    "review": cli_review.run,
    "reports": cli_reports.run,
    "metrics": _metrics,
    "valuation": _valuation,
    "valuation-models": _valuation_models,
    "prices": _prices,
    "dividends": _dividends,
    "observations": _observations,
}


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    settings = get_settings()
    configure_logging(settings.log_level)
    try:
        return COMMANDS[args.command](args, settings)
    except FinuraError as exc:
        print(f"error ({exc.code}): {exc.message}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
