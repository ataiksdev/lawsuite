# backend/app/workers/celery_app.py
from celery import Celery
from celery.schedules import crontab

from app.core.config import settings

# Not deployed: production runs these jobs inside the API instead (app/workers/scheduler.py).
# Kept for local use and in case a dedicated worker is added later.
celery_app = Celery(
    "legalops",
    broker=settings.redis_url,
    backend=settings.redis_url,
    include=["app.workers.tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    # WAT (West Africa Time, UTC+1, no DST) — matches the app's Nigerian
    # audience, so crontab hours below are Lagos wall-clock time, not UTC.
    timezone="Africa/Lagos",
    enable_utc=True,
    task_track_started=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    beat_schedule={
        # Phase 6: renew Drive webhook channels before they expire (daily at 03:00 WAT)
        "renew-webhook-channels-daily": {
            "task": "tasks.renew_expiring_webhook_channels",
            "schedule": crontab(hour=3, minute=0),
        },
        # Phase 9: generate monthly reports (1st of each month at 08:00 WAT)
        "generate-monthly-reports": {
            "task": "tasks.generate_scheduled_reports",
            "schedule": crontab(day_of_month=1, hour=8, minute=0),
        },
        # Email assignees of tasks due within the next 3 days (daily at 07:00 WAT)
        "task-due-soon-daily": {
            "task": "tasks.send_task_due_soon_emails",
            "schedule": crontab(hour=7, minute=0),
        },
        # Email the assigned lawyer + event creator about calendar events
        # starting within the next 24 hours (daily at 06:00 WAT)
        "calendar-event-due-daily": {
            "task": "tasks.send_calendar_event_due_emails",
            "schedule": crontab(hour=6, minute=0),
        },
        # Email each user their overdue + due-soon task digest (Monday 07:30 WAT)
        "weekly-digest": {
            "task": "tasks.send_weekly_digest_emails",
            "schedule": crontab(day_of_week=1, hour=7, minute=30),
        },
        # Email firm admins 7 days and 1 day before their free trial ends (daily at 09:00 WAT)
        "trial-ending-reminders-daily": {
            "task": "tasks.send_trial_ending_emails",
            "schedule": crontab(hour=9, minute=0),
        },
        # Flip sent/part_paid invoices past their due_date to overdue (daily at 01:00 WAT)
        "mark-overdue-invoices-daily": {
            "task": "tasks.mark_overdue_invoices",
            "schedule": crontab(hour=1, minute=0),
        },
    },
)
