# backend/app/workers/scheduler.py
"""
Runs the daily, weekly and monthly background jobs inside the API process.

Production runs one always-on API instance and no Celery worker, so the API
runs the schedule itself. Each job has a time of day in Lagos time (WAT). Once
a minute the loop checks which jobs are due for the current period (day, ISO
week or month) and runs each one at most once per period:

- A job is "claimed" by inserting a (job, period) row into scheduled_job_runs.
  The primary key makes the claim atomic, so a job never runs twice for one
  period, across restarts or with several API instances.
- If the API was asleep or redeploying at the scheduled time, the job runs as
  soon as it is back, later the same period. Free staging instances sleep when
  idle, so there jobs run on the first request after the scheduled time.

Turn it off with SCHEDULER_ENABLED=false (it is on by default only in staging
and production).
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import update
from sqlalchemy.dialects.postgresql import insert
from zoneinfo import ZoneInfo

logger = logging.getLogger("app.scheduler")

LAGOS = ZoneInfo("Africa/Lagos")
TICK_SECONDS = 60


@dataclass(frozen=True)
class Job:
    name: str
    every: str  # "day" | "week" | "month"
    hour: int
    minute: int
    run: Callable[[], Awaitable[object]]
    weekday: int = 0  # for "week": 0 = Monday
    day: int = 1  # for "month": day of month

    def due_period(self, now: datetime) -> str | None:
        """The period key this job is due for at `now`, or None if its time hasn't come yet this period."""
        local = now.astimezone(LAGOS)
        if self.every == "day":
            start = local.replace(hour=self.hour, minute=self.minute, second=0, microsecond=0)
            key = local.strftime("%Y-%m-%d")
        elif self.every == "week":
            monday = (local - timedelta(days=local.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
            start = (monday + timedelta(days=self.weekday)).replace(hour=self.hour, minute=self.minute)
            year, week, _ = local.isocalendar()
            key = f"{year}-W{week:02d}"
        elif self.every == "month":
            start = local.replace(day=self.day, hour=self.hour, minute=self.minute, second=0, microsecond=0)
            key = local.strftime("%Y-%m")
        else:
            raise ValueError(f"unknown schedule {self.every!r}")
        return key if local >= start else None


def _jobs() -> list[Job]:
    from app.workers import tasks

    return [
        Job("mark-overdue-invoices", "day", 1, 0, tasks._mark_overdue_invoices),
        Job("renew-drive-webhook-channels", "day", 3, 0, tasks._renew_expiring_channels),
        Job("calendar-events-due", "day", 6, 0, tasks._send_calendar_event_due_emails),
        Job("tasks-due-soon", "day", 7, 0, tasks._send_task_due_soon_emails),
        Job("weekly-digest", "week", 7, 30, tasks._send_weekly_digest_emails, weekday=0),
        Job("trial-ending-reminders", "day", 9, 0, tasks._send_trial_ending_emails),
    ]


async def _claim(job: Job, period: str) -> bool:
    from app.core.database import worker_session
    from app.models.scheduled_job_run import ScheduledJobRun

    async with worker_session() as db:
        result = await db.execute(
            insert(ScheduledJobRun)
            .values(job=job.name, period=period, started_at=datetime.now(timezone.utc))
            .on_conflict_do_nothing(index_elements=["job", "period"])
            .returning(ScheduledJobRun.job)
        )
        claimed = result.first() is not None
        await db.commit()
        return claimed


async def _record_finish(job: Job, period: str, error: str | None) -> None:
    from app.core.database import worker_session
    from app.models.scheduled_job_run import ScheduledJobRun

    async with worker_session() as db:
        await db.execute(
            update(ScheduledJobRun)
            .where(ScheduledJobRun.job == job.name, ScheduledJobRun.period == period)
            .values(finished_at=datetime.now(timezone.utc), error=error)
        )
        await db.commit()


async def run_due_jobs(now: datetime | None = None, jobs: list[Job] | None = None) -> list[str]:
    """Run every job that is due and not yet claimed for its period. Returns the names of jobs it ran."""
    now = now or datetime.now(timezone.utc)
    ran: list[str] = []
    for job in jobs if jobs is not None else _jobs():
        period = job.due_period(now)
        if period is None or not await _claim(job, period):
            continue
        logger.info("scheduler: running %s for %s", job.name, period)
        error = None
        try:
            await job.run()
        except Exception as exc:  # a failed job must not stop the others or the loop
            error = f"{type(exc).__name__}: {exc}"[:2000]
            logger.exception("scheduler: %s failed for %s", job.name, period)
        await _record_finish(job, period, error)
        ran.append(job.name)
    return ran


async def scheduler_loop() -> None:
    logger.info("scheduler: started")
    while True:
        try:
            await run_due_jobs()
        except asyncio.CancelledError:
            raise
        except Exception:
            # e.g. the database is briefly unreachable; try again next tick
            logger.exception("scheduler: tick failed")
        await asyncio.sleep(TICK_SECONDS)
