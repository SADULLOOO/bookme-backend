import logging

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from app.core.config import settings
from app.services.notification_service import send_due_reminders

logger = logging.getLogger(__name__)

scheduler = AsyncIOScheduler()


async def _run_reminder_job() -> None:
    try:
        sent = await send_due_reminders()
        if sent:
            logger.info("Sent %d booking reminder email(s)", sent)
    except Exception:
        logger.exception("Booking reminder job failed")


def start_scheduler() -> None:
    scheduler.add_job(
        _run_reminder_job,
        "interval",
        minutes=settings.reminder_check_interval_minutes,
        id="booking_reminders",
        replace_existing=True,
    )
    scheduler.start()


def stop_scheduler() -> None:
    scheduler.shutdown(wait=False)
