import uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.models.booking import Booking
from app.models.branch import Branch
from app.models.enums import BookingStatus, NotificationChannel, NotificationEvent, NotificationStatus
from app.models.membership import OrganizationMembership
from app.models.notification import Notification
from app.models.service import Service
from app.models.staff import StaffProfile
from app.models.user import User
from app.services import email_service


class _BookingContext:
    def __init__(self, booking: Booking, service: Service, staff_user: User, client: User, branch: Branch):
        self.booking = booking
        self.service = service
        self.staff_user = staff_user
        self.client = client
        self.branch = branch

    @property
    def when_local(self) -> str:
        tz = ZoneInfo(self.branch.timezone)
        local_dt = self.booking.start_time.astimezone(tz)
        return local_dt.strftime("%A, %B %d at %I:%M %p %Z")

    def email_context(self) -> dict:
        return {
            "client_name": self.client.full_name,
            "service_name": self.service.name,
            "staff_name": self.staff_user.full_name,
            "branch_name": self.branch.name,
            "when_local": self.when_local,
        }


async def _load_context(db: AsyncSession, booking_id: uuid.UUID) -> _BookingContext | None:
    booking = await db.get(Booking, booking_id)
    if booking is None:
        return None

    service = await db.get(Service, booking.service_id)
    branch = await db.get(Branch, booking.branch_id)
    client = await db.get(User, booking.client_id)

    result = await db.execute(
        select(User)
        .join(OrganizationMembership, OrganizationMembership.user_id == User.id)
        .join(StaffProfile, StaffProfile.membership_id == OrganizationMembership.id)
        .where(StaffProfile.id == booking.staff_id)
    )
    staff_user = result.scalar_one_or_none()

    if service is None or branch is None or client is None or staff_user is None:
        return None

    return _BookingContext(booking, service, staff_user, client, branch)


async def _record_notification(
    db: AsyncSession, booking_id: uuid.UUID, recipient_id: uuid.UUID, event: NotificationEvent, sent_ok: bool
) -> None:
    notification = Notification(
        booking_id=booking_id,
        recipient_id=recipient_id,
        channel=NotificationChannel.EMAIL,
        event_type=event,
        status=NotificationStatus.SENT if sent_ok else NotificationStatus.FAILED,
        sent_at=datetime.now(timezone.utc) if sent_ok else None,
    )
    db.add(notification)
    await db.commit()


async def notify_booking_created(booking_id: uuid.UUID) -> None:
    async with AsyncSessionLocal() as db:
        ctx = await _load_context(db, booking_id)
        if ctx is None:
            return
        try:
            await email_service.send_booking_confirmed_email(ctx.client.email, **ctx.email_context())
            await _record_notification(db, booking_id, ctx.client.id, NotificationEvent.BOOKING_CREATED, True)
        except Exception:
            await _record_notification(db, booking_id, ctx.client.id, NotificationEvent.BOOKING_CREATED, False)


async def notify_booking_cancelled(booking_id: uuid.UUID, reason: str | None) -> None:
    async with AsyncSessionLocal() as db:
        ctx = await _load_context(db, booking_id)
        if ctx is None:
            return
        try:
            await email_service.send_booking_cancelled_email(ctx.client.email, reason=reason, **ctx.email_context())
            await _record_notification(db, booking_id, ctx.client.id, NotificationEvent.BOOKING_CANCELLED, True)
        except Exception:
            await _record_notification(db, booking_id, ctx.client.id, NotificationEvent.BOOKING_CANCELLED, False)


async def send_due_reminders() -> int:
    """Send reminder emails for confirmed bookings starting within the reminder
    window that haven't already gotten one. Runs on its own schedule (see
    app/core/scheduler.py), not tied to any HTTP request. Returns count sent."""
    sent = 0
    async with AsyncSessionLocal() as db:
        now = datetime.now(timezone.utc)
        window_end = now + timedelta(minutes=settings.reminder_lead_minutes)

        result = await db.execute(
            select(Booking).where(
                Booking.status == BookingStatus.CONFIRMED,
                Booking.start_time > now,
                Booking.start_time <= window_end,
            )
        )
        candidates = list(result.scalars().all())

        for booking in candidates:
            existing = await db.execute(
                select(Notification.id).where(
                    Notification.booking_id == booking.id,
                    Notification.event_type == NotificationEvent.BOOKING_REMINDER,
                )
            )
            if existing.scalar_one_or_none() is not None:
                continue

            ctx = await _load_context(db, booking.id)
            if ctx is None:
                continue
            try:
                await email_service.send_booking_reminder_email(ctx.client.email, **ctx.email_context())
                await _record_notification(db, booking.id, ctx.client.id, NotificationEvent.BOOKING_REMINDER, True)
                sent += 1
            except Exception:
                await _record_notification(db, booking.id, ctx.client.id, NotificationEvent.BOOKING_REMINDER, False)

    return sent
