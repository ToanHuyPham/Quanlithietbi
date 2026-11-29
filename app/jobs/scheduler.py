from __future__ import annotations

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from app.core.config import get_settings
from app.jobs.maintenance_jobs import (
    check_overdue_loans,
    check_pending_handovers_too_long,
    cleanup_expired_records,
)
from app.jobs.warranty_job import check_expiring_warranties

scheduler = BackgroundScheduler(timezone="UTC")


def start_scheduler() -> None:
    if scheduler.running:
        return
    settings = get_settings()
    scheduler.add_job(
        check_expiring_warranties,
        trigger=CronTrigger(
            hour=settings.WARRANTY_JOB_HOUR_UTC,
            minute=settings.WARRANTY_JOB_MINUTE_UTC,
        ),
        id="daily_warranty_expiry_check",
        replace_existing=True,
    )
    scheduler.add_job(
        check_overdue_loans,
        trigger=CronTrigger(hour=2, minute=0),
        id="daily_overdue_loan_check",
        replace_existing=True,
    )
    scheduler.add_job(
        check_pending_handovers_too_long,
        trigger=CronTrigger(hour=2, minute=30),
        id="daily_pending_handover_alert",
        replace_existing=True,
    )
    scheduler.add_job(
        cleanup_expired_records,
        trigger=CronTrigger(hour=3, minute=0),
        id="daily_expired_records_cleanup",
        replace_existing=True,
    )
    scheduler.start()


def stop_scheduler() -> None:
    if scheduler.running:
        scheduler.shutdown(wait=False)
