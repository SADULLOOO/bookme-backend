import uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.models.booking import Booking
from app.models.branch import Branch
from app.models.enums import (
    BookingStatus,
    NotificationChannel,
    NotificationEvent,
    NotificationKind,
    NotificationStatus,
)
from app.models.membership import OrganizationMembership
from app.models.notification import Notification
from app.models.organization import Organization
from app.models.service import Service
from app.models.staff import StaffProfile
from app.models.user import User
from app.services import email_service, notification_hub, risk_service, waitlist_service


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

        await notification_hub.push(
            db,
            ctx.client.id,
            NotificationKind.BOOKING_CONFIRMED,
            "Booking confirmed",
            f"{ctx.service.name} with {ctx.staff_user.full_name} — {ctx.when_local}",
            link="/app/bookings",
            title_key="notif.bookingConfirmed.title",
            body_key="notif.bookingConfirmed.body",
            params={"service": ctx.service.name, "staff": ctx.staff_user.full_name, "start_time": ctx.booking.start_time.isoformat()},
        )
        await notification_hub.push(
            db,
            ctx.staff_user.id,
            NotificationKind.BOOKING_CREATED,
            "New booking",
            f"{ctx.client.full_name} booked {ctx.service.name} — {ctx.when_local}",
            link="/app/dashboard",
            title_key="notif.newBooking.title",
            body_key="notif.newBooking.body",
            params={"client": ctx.client.full_name, "service": ctx.service.name, "start_time": ctx.booking.start_time.isoformat()},
        )


async def notify_booking_completed(booking_id: uuid.UUID) -> None:
    async with AsyncSessionLocal() as db:
        ctx = await _load_context(db, booking_id)
        if ctx is None:
            return
        await notification_hub.push(
            db,
            ctx.client.id,
            NotificationKind.BOOKING_COMPLETED,
            "Visit complete",
            f"How was {ctx.service.name} with {ctx.staff_user.full_name}? Leave a review.",
            link="/app/bookings",
            title_key="notif.visitComplete.title",
            body_key="notif.visitComplete.body",
            params={"service": ctx.service.name, "staff": ctx.staff_user.full_name},
        )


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

        cancelled_body = f"{ctx.service.name} with {ctx.staff_user.full_name} — {ctx.when_local}"
        cancelled_params = {
            "service": ctx.service.name,
            "staff": ctx.staff_user.full_name,
            "start_time": ctx.booking.start_time.isoformat(),
        }
        # Both sides get notified — whichever one didn't act just sees it land
        # in their bell; the one who cancelled sees their own action confirmed,
        # same as most booking apps.
        await notification_hub.push(
            db, ctx.client.id, NotificationKind.BOOKING_CANCELLED, "Booking cancelled", cancelled_body,
            link="/app/bookings",
            title_key="notif.bookingCancelled.title", body_key="notif.bookingCancelled.body", params=cancelled_params,
        )
        await notification_hub.push(
            db, ctx.staff_user.id, NotificationKind.BOOKING_CANCELLED, "Booking cancelled", cancelled_body,
            link="/app/dashboard",
            title_key="notif.bookingCancelled.title", body_key="notif.bookingCancelled.body", params=cancelled_params,
        )

        match = await waitlist_service.find_and_notify_match(db, ctx.booking)
        if match is not None:
            waitlisted_user = await db.get(User, match.client_id)
            if waitlisted_user is not None:
                waitlist_context = {
                    "client_name": waitlisted_user.full_name,
                    "service_name": ctx.service.name,
                    "branch_name": ctx.branch.name,
                    "waitlist_date": match.date.strftime("%A, %B %d"),
                }
                try:
                    await email_service.send_waitlist_available_email(waitlisted_user.email, **waitlist_context)
                    await _record_notification(
                        db, booking_id, waitlisted_user.id, NotificationEvent.WAITLIST_AVAILABLE, True
                    )
                except Exception:
                    await _record_notification(
                        db, booking_id, waitlisted_user.id, NotificationEvent.WAITLIST_AVAILABLE, False
                    )
                organization = await db.get(Organization, ctx.booking.organization_id)
                await notification_hub.push(
                    db,
                    waitlisted_user.id,
                    NotificationKind.WAITLIST_AVAILABLE,
                    "A spot opened up",
                    f"{ctx.service.name} at {ctx.branch.name} on {match.date.strftime('%A, %B %d')}",
                    link=f"/{organization.slug}" if organization else None,
                    title_key="notif.waitlistAvailable.title",
                    body_key="notif.waitlistAvailable.body",
                    params={"service": ctx.service.name, "branch": ctx.branch.name, "date": match.date.isoformat()},
                )


async def _send_window_reminders(
    db: AsyncSession, now: datetime, lead_minutes: int, event: NotificationEvent, high_risk_only: bool
) -> int:
    window_end = now + timedelta(minutes=lead_minutes)
    result = await db.execute(
        select(Booking).where(
            Booking.status == BookingStatus.CONFIRMED,
            Booking.start_time > now,
            Booking.start_time <= window_end,
        )
    )
    candidates = list(result.scalars().all())

    sent = 0
    for booking in candidates:
        existing = await db.execute(
            select(Notification.id).where(
                Notification.booking_id == booking.id,
                Notification.event_type == event,
            )
        )
        if existing.scalar_one_or_none() is not None:
            continue

        if high_risk_only:
            risk = await risk_service.get_client_no_show_risk(db, booking.organization_id, booking.client_id)
            if not risk.is_high:
                continue

        ctx = await _load_context(db, booking.id)
        if ctx is None:
            continue
        try:
            await email_service.send_booking_reminder_email(ctx.client.email, **ctx.email_context())
            await _record_notification(db, booking.id, ctx.client.id, event, True)
            sent += 1
        except Exception:
            await _record_notification(db, booking.id, ctx.client.id, event, False)

    return sent


async def send_due_reminders() -> int:
    """Send reminder emails for confirmed bookings starting within the reminder
    window that haven't already gotten one. Runs on its own schedule (see
    app/core/scheduler.py), not tied to any HTTP request. Clients with a high
    no-show risk score (see risk_service) additionally get an earlier
    heads-up reminder, on top of the standard one everyone gets. Returns
    total count sent across both windows."""
    async with AsyncSessionLocal() as db:
        now = datetime.now(timezone.utc)
        standard_sent = await _send_window_reminders(
            db, now, settings.reminder_lead_minutes, NotificationEvent.BOOKING_REMINDER, high_risk_only=False
        )
        early_sent = await _send_window_reminders(
            db,
            now,
            settings.high_risk_reminder_lead_minutes,
            NotificationEvent.BOOKING_REMINDER_EARLY,
            high_risk_only=True,
        )
    return standard_sent + early_sent
