"""``python -m finura.cli review ...``: batch review from the command line.

Decisions are recorded as made by the configured operator (``FINURA_OPERATOR_NAME``),
the same actor the API records, so a batch previewed here can be applied in the
web app and vice versa.
"""

import argparse
import uuid
from collections import Counter
from datetime import date

from sqlalchemy.orm import Session

from finura.companies.service import get_company_by_symbol
from finura.core.config import Settings
from finura.db.session import session_scope
from finura.financials.enums import PeriodType, StatementScope, StatementType
from finura.ingestion import auto_approval, batch_review
from finura.ingestion.models import BatchDecision, ReviewBatch
from finura.ingestion.schemas import BatchFilters


def _show(batch: ReviewBatch, *, session: Session) -> None:
    candidates = batch_review.batch_candidates(session, batch)
    print(
        f"{'#':>3}  {'status':<14} {'page':>4}  {'concept':<38} {'scope':<14} "
        f"{'period':<26} {'printed':>16}  {'normalized':>18}  issues"
    )
    for item, c in zip(batch.items, candidates, strict=True):
        period = f"{c.period_type.value if c.period_type else '?'} {c.period_end or '?'}"
        issues = ",".join(sorted({i["code"] for i in c.issues})) or "-"
        print(
            f"{item.position + 1:>3}  {c.status.value:<14} {c.page_number or '?':>4}  "
            f"{(c.concept or '(unmapped)')[:38]:<38} "
            f"{c.statement_scope.value if c.statement_scope else '?':<14} {period:<26} "
            f"{c.original_value:>16}  {c.normalized_value!s:>18}  {issues}"
        )
    print()
    print(f"batch:        {batch.id}")
    print(f"decision:     {batch.decision.value}")
    print(f"status:       {batch.status.value}")
    print(f"items:        {batch.item_count}")
    print(f"filters:      {batch.filters or '(none)'}")
    print(f"acknowledged: {', '.join(batch.acknowledged_warnings) or '(no warnings accepted)'}")
    print(f"previewed by: {batch.created_by}, expires {batch.expires_at:%Y-%m-%d %H:%M %Z}")
    if batch.applied_at:
        print(f"applied by:   {batch.applied_by} at {batch.applied_at:%Y-%m-%d %H:%M %Z}")
        print(f"note:         {batch.note}")


def _preview(args: argparse.Namespace, settings: Settings) -> int:
    filters = BatchFilters(
        document_id=args.document,
        statement_type=args.statement,
        statement_scope=args.scope,
        period_type=args.period_type,
        period_end=args.period_end,
        concept=args.concept,
    )
    with session_scope() as session:
        batch = batch_review.create_batch(
            session,
            company_symbol=args.company,
            decision=BatchDecision(args.decision),
            filters=filters,
            acknowledge_warnings=frozenset(args.acknowledge_warning or []),
            actor=settings.operator_actor,
            settings=settings,
        )
        _show(batch, session=session)
        print()
        print("Nothing has been decided. To confirm, run:")
        print(
            f"  python -m finura.cli review apply --batch {batch.id} "
            f'--confirm-count {batch.item_count} --note "<why these values are correct>"'
        )
    return 0


def _show_command(args: argparse.Namespace, settings: Settings) -> int:
    with session_scope() as session:
        _show(batch_review.get_batch(session, args.batch), session=session)
    return 0


def _apply(args: argparse.Namespace, settings: Settings) -> int:
    with session_scope() as session:
        batch = batch_review.apply_batch(
            session,
            args.batch,
            actor=settings.operator_actor,
            note=args.note,
            confirm_item_count=args.confirm_count,
        )
        print(f"{batch.decision.value}d {batch.item_count} candidates in batch {batch.id}")
    return 0


def _cancel(args: argparse.Namespace, settings: Settings) -> int:
    with session_scope() as session:
        batch = batch_review.cancel_batch(session, args.batch, actor=settings.operator_actor)
        print(f"batch {batch.id} cancelled; nothing was decided")
    return 0


def _audit(args: argparse.Namespace, settings: Settings) -> int:
    with session_scope() as session:
        events = batch_review.batch_audit(session, args.batch)
        for event in events:
            evidence = event.evidence or {}
            print(
                f"{event.created_at:%Y-%m-%d %H:%M:%S} {event.action.value:<9} "
                f"{event.actor:<20} candidate {event.candidate_id}  "
                f"{evidence.get('concept')} {evidence.get('period_end')} "
                f"{evidence.get('original_value')} (page {evidence.get('page_number')} of "
                f"'{evidence.get('document_title')}', fact {evidence.get('approved_fact_id')})"
            )
        print(f"{len(events)} audit events")
    return 0


def _auto(args: argparse.Namespace, settings: Settings) -> int:
    with session_scope() as session:
        company = get_company_by_symbol(session, args.company)
        result = auto_approval.run(
            session, company.id, triggered_by=settings.operator_actor, apply=args.apply
        )
        for evaluation in result.approvable:
            c = evaluation.candidate
            period = f"{c.period_type.value if c.period_type else '?'} {c.period_end or '?'}"
            print(
                f"p.{c.page_number or '?':<4} {(c.concept or '?')[:38]:<38} "
                f"{c.statement_scope.value if c.statement_scope else '?':<14} {period:<23} "
                f"{c.normalized_value!s:>18}"
            )
            for finding in evaluation.corroborations:
                print(f"       {finding.code.value}: {finding.message}")
        reasons = Counter(
            finding.code.value
            for evaluation in result.evaluations
            for finding in evaluation.reasons
        )
        print()
        print(f"policy:     {auto_approval.POLICY_VERSION} (actor {auto_approval.POLICY_ACTOR})")
        print(f"pending:    {len(result.evaluations)}")
        print(f"approvable: {len(result.approvable)}")
        print(f"left for a person: {len(result.evaluations) - len(result.approvable)}, because:")
        for code, count in reasons.most_common():
            print(f"  {code:<20} {count}")
        print()
        if not result.applied:
            print("Nothing has been approved. To approve the values listed above, add --apply.")
        else:
            print(f"approved {len(result.approvable)} candidates")
    return 0


def register(commands: "argparse._SubParsersAction[argparse.ArgumentParser]") -> None:
    review = commands.add_parser(
        "review", help="batch review: preview, then explicitly apply one decision"
    )
    actions = review.add_subparsers(dest="review_command", required=True)

    preview = actions.add_parser("preview", help="list the exact candidates a batch would decide")
    preview.add_argument("--company", required=True, help="PSX symbol, e.g. FFC")
    preview.add_argument("--decision", required=True, choices=[d.value for d in BatchDecision])
    preview.add_argument("--document", type=uuid.UUID)
    preview.add_argument("--statement", type=StatementType, choices=list(StatementType))
    preview.add_argument("--scope", type=StatementScope, choices=list(StatementScope))
    preview.add_argument("--period-type", type=PeriodType, choices=list(PeriodType))
    preview.add_argument("--period-end", type=date.fromisoformat, help="YYYY-MM-DD")
    preview.add_argument("--concept")
    preview.add_argument(
        "--acknowledge-warning",
        action="append",
        metavar="CODE",
        help="approve batches only: also include candidates whose only warnings are these codes",
    )

    for name, help_text in (
        ("show", "show a batch and the current state of its candidates"),
        ("cancel", "cancel a previewed batch"),
        ("audit", "list the audit events a batch produced"),
    ):
        action = actions.add_parser(name, help=help_text)
        action.add_argument("--batch", type=uuid.UUID, required=True)

    auto = actions.add_parser(
        "auto",
        help=f"list (or with --apply, approve) values another official document "
        f"or a full-precision source "
        f"corroborates, under policy {auto_approval.POLICY_VERSION}",
    )
    auto.add_argument("--company", required=True, help="PSX symbol, e.g. FFC")
    auto.add_argument(
        "--apply", action="store_true", help="approve every listed value (all or nothing)"
    )

    apply = actions.add_parser("apply", help="confirm and apply a previewed batch")
    apply.add_argument("--batch", type=uuid.UUID, required=True)
    apply.add_argument(
        "--confirm-count", type=int, required=True, help="the item count shown by the preview"
    )
    apply.add_argument("--note", required=True, help="the review note recorded for every item")


COMMANDS = {
    "preview": _preview,
    "show": _show_command,
    "apply": _apply,
    "cancel": _cancel,
    "audit": _audit,
    "auto": _auto,
}


def run(args: argparse.Namespace, settings: Settings) -> int:
    return COMMANDS[args.review_command](args, settings)
