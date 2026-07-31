import uuid
from datetime import date as date_type
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.booking import Booking
from app.models.branch import Branch
from app.models.enums import BookingStatus
from app.models.schedule import ScheduleException, WorkingHours
from app.models.service import Service
from app.models.staff import StaffProfile, StaffService

UTC = ZoneInfo("UTC")
SLOT_GRANULARITY_MINUTES = 15


async def get_available_slots(
    db: AsyncSession,
    organization_id: uuid.UUID,
    staff_id: uuid.UUID,
    service_id: uuid.UUID,
    target_date: date_type,
) -> list[datetime]:
    staff = await db.get(StaffProfile, staff_id)
    if staff is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Staff member not found")

    branch = await db.get(Branch, staff.branch_id)
    if branch is None or branch.organization_id != organization_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Staff member not found")

    result = await db.execute(
        select(Service).where(Service.id == service_id, Service.organization_id == organization_id)
    )
    service = result.scalar_one_or_none()
    if service is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Service not found")

    result = await db.execute(
        select(StaffService).where(StaffService.staff_id == staff_id, StaffService.service_id == service_id)
    )
    assignment = result.scalar_one_or_none()
    if assignment is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="This staff member does not perform this service"
        )

    duration_minutes = assignment.duration_override_minutes or service.duration_minutes
    buffer_before = timedelta(minutes=service.buffer_before_minutes)
    buffer_after = timedelta(minutes=service.buffer_after_minutes)

    tz = ZoneInfo(branch.timezone)
    day_of_week = target_date.weekday()  # Monday=0 .. Sunday=6, matches WorkingHours convention

    result = await db.execute(
        select(WorkingHours).where(
            WorkingHours.staff_id == staff_id,
            WorkingHours.day_of_week == day_of_week,
            WorkingHours.is_active.is_(True),
        )
    )
    working_windows = [(wh.start_time, wh.end_time) for wh in result.scalars().all()]
    if not working_windows:
        return []

    result = await db.execute(
        select(ScheduleException).where(
            ScheduleException.staff_id == staff_id, ScheduleException.date == target_date
        )
    )
    exceptions = list(result.scalars().all())
    if any(exc.start_time is None or exc.end_time is None for exc in exceptions):
        return []  # whole day off / holiday

    exception_windows = [(exc.start_time, exc.end_time) for exc in exceptions]

    def local_dt(t: time) -> datetime:
        return datetime.combine(target_date, t, tzinfo=tz)

    day_start_utc = local_dt(time(0, 0)).astimezone(UTC)
    day_end_utc = (local_dt(time(0, 0)) + timedelta(days=1)).astimezone(UTC)

    result = await db.execute(
        select(Booking).where(
            Booking.staff_id == staff_id,
            Booking.status.notin_([BookingStatus.CANCELLED, BookingStatus.NO_SHOW]),
            Booking.blocked_end > day_start_utc,
            Booking.blocked_start < day_end_utc,
        )
    )
    existing_bookings = [(b.blocked_start, b.blocked_end) for b in result.scalars().all()]

    slot_duration = timedelta(minutes=duration_minutes)
    step = timedelta(minutes=SLOT_GRANULARITY_MINUTES)
    now_utc = datetime.now(UTC)

    available: list[datetime] = []

    for win_start, win_end in working_windows:
        window_start_dt = local_dt(win_start)
        window_end_dt = local_dt(win_end)

        cursor = window_start_dt
        while cursor + slot_duration <= window_end_dt:
            slot_start_utc = cursor.astimezone(UTC)
            slot_end_utc = (cursor + slot_duration).astimezone(UTC)

            if slot_start_utc <= now_utc:
                cursor += step
                continue

            blocked_start = slot_start_utc - buffer_before
            blocked_end = slot_end_utc + buffer_after

            overlaps_booking = any(
                blocked_start < existing_end and existing_start < blocked_end
                for existing_start, existing_end in existing_bookings
            )
            overlaps_exception = any(
                cursor < local_dt(exc_end) and local_dt(exc_start) < cursor + slot_duration
                for exc_start, exc_end in exception_windows
            )

            if not overlaps_booking and not overlaps_exception:
                available.append(slot_start_utc)

            cursor += step

    return available
