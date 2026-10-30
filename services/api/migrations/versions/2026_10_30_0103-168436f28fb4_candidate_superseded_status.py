"""candidate superseded status

Re-extraction retires undecided candidates as ``superseded``. Enum values are
VARCHAR + CHECK constraints, which autogenerate does not diff, so the
constraints are replaced here explicitly.

Revision ID: 168436f28fb4
Revises: 861e5417bfd1
Create Date: 2026-10-30 01:03:53.363933

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "168436f28fb4"
down_revision: str | Sequence[str] | None = "861e5417bfd1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


STATUSES = ("pending_review", "blocked", "approved", "rejected")
ACTIONS = ("approved", "rejected", "revalidated")

CONSTRAINTS = (
    # (table, constraint, column, values before, values after)
    ("candidate_facts", "ck_candidate_facts_candidate_status", "status", STATUSES),
    (
        "candidate_review_events",
        "ck_candidate_review_events_review_from_status",
        "from_status",
        STATUSES,
    ),
    (
        "candidate_review_events",
        "ck_candidate_review_events_review_to_status",
        "to_status",
        STATUSES,
    ),
    ("candidate_review_events", "ck_candidate_review_events_review_action", "action", ACTIONS),
)


def _replace(values_for: dict[str, tuple[str, ...]]) -> None:
    for table, name, column, base in CONSTRAINTS:
        values = values_for.get(name, base)
        op.drop_constraint(op.f(name), table, type_="check")
        allowed = ", ".join(f"'{v}'" for v in values)
        op.create_check_constraint(op.f(name), table, f"{column} IN ({allowed})")


def upgrade() -> None:
    """Allow the superseded status and action."""
    _replace({name: (*base, "superseded") for _, name, _, base in CONSTRAINTS})


def downgrade() -> None:
    """Disallow superseded (fails if any superseded rows exist, by design)."""
    _replace({})
