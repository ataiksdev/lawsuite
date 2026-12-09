# backend/app/models/scheduled_job_run.py
from datetime import datetime, timezone

from sqlalchemy import DateTime, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class ScheduledJobRun(Base):
    """One row per scheduled job per period (e.g. "trial-ending-reminders" on 2027-01-05).

    The primary key is the lock: an instance runs a job only if it managed to
    insert the row, so a job never runs twice for the same period, even across
    restarts or with more than one API instance.
    """

    __tablename__ = "scheduled_job_runs"

    job: Mapped[str] = mapped_column(String(100), primary_key=True)
    period: Mapped[str] = mapped_column(String(20), primary_key=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(Text)
