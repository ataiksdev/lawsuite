"""In-process scheduler (app/workers/scheduler.py): when jobs are due, and that each runs once per period."""

from contextlib import asynccontextmanager
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select

from app.workers.scheduler import Job, run_due_jobs


def _utc(*args) -> datetime:
    return datetime(*args, tzinfo=timezone.utc)


# Lagos is UTC+1, so 07:00 WAT is 06:00 UTC.


def test_daily_job_is_due_from_its_lagos_time_until_midnight():
    job = Job("x", "day", 7, 0, AsyncMock())
    assert job.due_period(_utc(2027, 1, 5, 5, 59)) is None
    assert job.due_period(_utc(2027, 1, 5, 6, 0)) == "2027-01-05"
    assert job.due_period(_utc(2027, 1, 5, 22, 59)) == "2027-01-05"
    # 23:30 UTC is already 00:30 the next day in Lagos, before 07:00
    assert job.due_period(_utc(2027, 1, 5, 23, 30)) is None


def test_weekly_job_is_due_from_monday_and_caught_up_later_in_the_week():
    job = Job("x", "week", 7, 30, AsyncMock(), weekday=0)
    # 2027-01-04 is a Monday
    assert job.due_period(_utc(2027, 1, 4, 6, 0)) is None
    assert job.due_period(_utc(2027, 1, 4, 6, 30)) == "2027-W01"
    assert job.due_period(_utc(2027, 1, 7, 12, 0)) == "2027-W01"


def test_monthly_job_is_due_from_its_day():
    job = Job("x", "month", 8, 0, AsyncMock(), day=1)
    assert job.due_period(_utc(2027, 2, 1, 6, 59)) is None
    assert job.due_period(_utc(2027, 2, 1, 7, 0)) == "2027-02"
    assert job.due_period(_utc(2027, 2, 15, 7, 0)) == "2027-02"


@pytest.fixture
def worker_db(db_session):
    @asynccontextmanager
    async def fake_worker_session():
        yield db_session

    with patch("app.core.database.worker_session", new=fake_worker_session):
        yield db_session


async def test_due_job_runs_once_per_period(worker_db):
    run = AsyncMock()
    jobs = [Job("daily", "day", 7, 0, run)]

    assert await run_due_jobs(_utc(2027, 1, 5, 5, 0), jobs) == []
    assert await run_due_jobs(_utc(2027, 1, 5, 6, 1), jobs) == ["daily"]
    assert await run_due_jobs(_utc(2027, 1, 5, 9, 0), jobs) == []  # same day: not again
    assert await run_due_jobs(_utc(2027, 1, 6, 6, 1), jobs) == ["daily"]  # next day
    assert run.await_count == 2


async def test_a_claimed_period_is_not_run_by_another_instance(worker_db):
    from app.models.scheduled_job_run import ScheduledJobRun

    worker_db.add(ScheduledJobRun(job="daily", period="2027-01-05", started_at=_utc(2027, 1, 5, 6, 0)))
    await worker_db.commit()
    run = AsyncMock()

    assert await run_due_jobs(_utc(2027, 1, 5, 6, 1), [Job("daily", "day", 7, 0, run)]) == []
    run.assert_not_awaited()


async def test_a_failing_job_is_recorded_and_does_not_stop_the_others(worker_db):
    from app.models.scheduled_job_run import ScheduledJobRun

    ok = AsyncMock()
    jobs = [
        Job("broken", "day", 7, 0, AsyncMock(side_effect=RuntimeError("smtp down"))),
        Job("fine", "day", 7, 0, ok),
    ]

    assert await run_due_jobs(_utc(2027, 1, 5, 6, 1), jobs) == ["broken", "fine"]
    ok.assert_awaited_once()
    rows = {r.job: r for r in (await worker_db.execute(select(ScheduledJobRun))).scalars()}
    assert rows["broken"].error == "RuntimeError: smtp down"
    assert rows["broken"].finished_at is not None
    assert rows["fine"].error is None


async def test_real_jobs_run_against_the_database(worker_db):
    """The real job list runs end to end (no email provider configured, so nothing is sent)."""
    ran = await run_due_jobs(_utc(2027, 1, 4, 22, 0))  # Monday 23:00 in Lagos: every daily job and the digest
    assert sorted(ran) == sorted(
        [
            "mark-overdue-invoices",
            "renew-drive-webhook-channels",
            "calendar-events-due",
            "tasks-due-soon",
            "weekly-digest",
            "trial-ending-reminders",
        ]
    )


def test_scheduler_is_on_only_in_staging_and_production_unless_set():
    from app.core.config import Settings

    assert Settings(app_env="production").run_scheduler is True
    assert Settings(app_env="staging").run_scheduler is True
    assert Settings(app_env="development").run_scheduler is False
    assert Settings(app_env="production", scheduler_enabled=False).run_scheduler is False
