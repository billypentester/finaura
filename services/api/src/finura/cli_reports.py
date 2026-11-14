"""``python -m finura.cli reports ...``: find and fetch companies' results reports.

Announcements come from the owner's market database (``FINURA_MARKET_DATABASE_*``);
the PDFs from PSX. Fetched reports are registered and extracted here, in this
process, and the corroboration policy runs after each extraction.
"""

import argparse
import sys

from finura.core.config import Settings
from finura.db.session import session_scope
from finura.ingestion import service as ingestion
from finura.reports import service
from finura.reports.market_database import ResultAnnouncement, company_result_announcements


def _line(announcement: ResultAnnouncement) -> str:
    return (
        f"{announcement.posted_on}  {announcement.reference:>8}  "
        f"period {announcement.period_end or '?'!s:<10}  {announcement.title}"
    )


def _discover(args: argparse.Namespace, settings: Settings) -> int:
    symbol = args.symbol.upper()
    announcements = company_result_announcements(settings, symbol)
    with session_scope() as session:
        found = service.discover(session, symbol, announcements)
    for report in found:
        state = f"stored ({report.document_id})" if report.document_id else "new"
        print(f"{_line(report.announcement)}\n    {report.announcement.pdf_url}  {state}")
    new = sum(report.document_id is None for report in found)
    print(f"\n{len(found)} results announcements with a PDF; {new} not stored yet")
    if new:
        print(f"To download and extract them: python -m finura.cli reports fetch --symbol {symbol}")
    return 0


def _fetch(args: argparse.Namespace, settings: Settings) -> int:
    if args.ocr:
        settings = settings.model_copy(update={"ocr_enabled": True})
    symbol = args.symbol.upper()
    fetched = service.fetch_new(
        session_scope,
        symbol,
        company_result_announcements(settings, symbol),
        settings=settings,
        actor=settings.operator_actor,
    )
    failed = 0
    for report in fetched:
        print(_line(report.announcement))
        if report.outcome is service.FetchOutcome.REGISTERED and report.job_id is not None:
            print(f"    registered document {report.document_id}; extracting ...", file=sys.stderr)
            ingestion.run_job(session_scope, report.job_id, settings=settings)
            with session_scope() as session:
                job = ingestion.get_job(session, report.job_id)
                counts = ingestion.candidate_counts(session, job.id)
            summary = ", ".join(f"{n} {status.value}" for status, n in counts.items() if n)
            print(f"    job {job.id}: {job.status.value}; {summary or 'no candidates'}")
            if job.error_message:
                failed += 1
                print(f"    {job.error_message}")
        else:
            failed += report.outcome is service.FetchOutcome.FAILED
            print(f"    {report.outcome.value}: {report.message}")
    print(f"\n{len(fetched)} new reports; {failed} failed")
    return 1 if failed else 0


def register(commands: "argparse._SubParsersAction[argparse.ArgumentParser]") -> None:
    reports = commands.add_parser(
        "reports", help="find and fetch financial-results reports announced on PSX"
    )
    actions = reports.add_subparsers(dest="reports_command", required=True)
    discover = actions.add_parser(
        "discover", help="list results announcements and whether each report is stored"
    )
    discover.add_argument("--symbol", required=True, help="PSX symbol, e.g. EFERT")
    fetch = actions.add_parser(
        "fetch", help="download, register and extract every report not stored yet"
    )
    fetch.add_argument("--symbol", required=True, help="PSX symbol, e.g. EFERT")
    fetch.add_argument(
        "--ocr", action="store_true", help="enable OCR for scanned pages (many reports are scans)"
    )


COMMANDS = {"discover": _discover, "fetch": _fetch}


def run(args: argparse.Namespace, settings: Settings) -> int:
    return COMMANDS[args.reports_command](args, settings)
