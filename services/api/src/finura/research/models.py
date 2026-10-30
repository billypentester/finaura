import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from finura.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, enum_column_type
from finura.research.state import RunStatus


class ResearchRun(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "research_runs"

    company_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("companies.id"), index=True)
    request_text: Mapped[str] = mapped_column(Text)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), unique=True)
    status: Mapped[RunStatus] = mapped_column(enum_column_type(RunStatus, "run_status"), index=True)
    current_step: Mapped[str | None] = mapped_column(String(64))
    attempt: Mapped[int] = mapped_column(default=0)
    pipeline_version: Mapped[str] = mapped_column(String(32))
    warnings: Mapped[list[str]] = mapped_column(JSONB, default=list)
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_message: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]

    __table_args__ = (
        CheckConstraint("length(trim(request_text)) > 0", name="request_text_present"),
        CheckConstraint("attempt >= 0", name="attempt_non_negative"),
        CheckConstraint(
            "status <> 'failed' OR error_code IS NOT NULL", name="failed_has_error_code"
        ),
        CheckConstraint(
            "(status IN ('completed', 'completed_with_warnings', 'cancelled')) "
            "= (finished_at IS NOT NULL)",
            name="finished_at_iff_terminal",
        ),
    )
