import uuid
from datetime import date as date_type

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.schedule import ScheduleException, WorkingHours
from app.models.staff import StaffProfile
from app.schemas.schedule import ScheduleExceptionCreate, WorkingHoursCreate, WorkingHoursUpdate

MAX_STAFF_SCHEDULE_EDITS_PER_DAY = 3


async def enforce_daily_edit_limit(db: AsyncSession, staff_id: uuid.UUID) -> None:
    """Only called when a STAFF member is editing their own hours (see
    schedule.py's require_staff_schedule_access) — OWNER/ADMIN edits skip
    this entirely. Counts create/update/delete together, resetting at
    midnight local-to-the-server-clock, per the explicit "3 edits a day,
    then wait until tomorrow" anti-abuse requirement."""
    staff = await db.get(StaffProfile, staff_id)
    if staff is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Staff profile not found")
    today = date_type.today()
    if staff.schedule_edit_date != today:
        staff.schedule_edit_date = today
        staff.schedule_edit_count = 0
    if staff.schedule_edit_count >= MAX_STAFF_SCHEDULE_EDITS_PER_DAY:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"You can only change your schedule {MAX_STAFF_SCHEDULE_EDITS_PER_DAY} times a day — try again tomorrow",
        )
    staff.schedule_edit_count += 1
    await db.commit()


async def create_working_hours(db: AsyncSession, staff_id: uuid.UUID, data: WorkingHoursCreate) -> WorkingHours:
    wh = WorkingHours(
        staff_id=staff_id, day_of_week=data.day_of_week, start_time=data.start_time, end_time=data.end_time
    )
    db.add(wh)
    await db.commit()
    await db.refresh(wh)
    return wh


async def list_working_hours(db: AsyncSession, staff_id: uuid.UUID) -> list[WorkingHours]:
    result = await db.execute(
        select(WorkingHours).where(WorkingHours.staff_id == staff_id).order_by(WorkingHours.day_of_week)
    )
    return list(result.scalars().all())


async def get_working_hours_or_404(db: AsyncSession, staff_id: uuid.UUID, wh_id: uuid.UUID) -> WorkingHours:
    result = await db.execute(select(WorkingHours).where(WorkingHours.id == wh_id, WorkingHours.staff_id == staff_id))
    wh = result.scalar_one_or_none()
    if wh is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Working hours entry not found")
    return wh


async def update_working_hours(
    db: AsyncSession, staff_id: uuid.UUID, wh_id: uuid.UUID, data: WorkingHoursUpdate
) -> WorkingHours:
    wh = await get_working_hours_or_404(db, staff_id, wh_id)
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(wh, field, value)
    await db.commit()
    await db.refresh(wh)
    return wh


async def delete_working_hours(db: AsyncSession, staff_id: uuid.UUID, wh_id: uuid.UUID) -> None:
    wh = await get_working_hours_or_404(db, staff_id, wh_id)
    await db.delete(wh)
    await db.commit()


async def create_schedule_exception(
    db: AsyncSession, staff_id: uuid.UUID, data: ScheduleExceptionCreate
) -> ScheduleException:
    exc = ScheduleException(
        staff_id=staff_id,
        date=data.date,
        start_time=data.start_time,
        end_time=data.end_time,
        type=data.type,
        reason=data.reason,
    )
    db.add(exc)
    await db.commit()
    await db.refresh(exc)
    return exc


async def list_schedule_exceptions(db: AsyncSession, staff_id: uuid.UUID) -> list[ScheduleException]:
    result = await db.execute(
        select(ScheduleException).where(ScheduleException.staff_id == staff_id).order_by(ScheduleException.date)
    )
    return list(result.scalars().all())


async def get_schedule_exception_or_404(
    db: AsyncSession, staff_id: uuid.UUID, exception_id: uuid.UUID
) -> ScheduleException:
    result = await db.execute(
        select(ScheduleException).where(
            ScheduleException.id == exception_id, ScheduleException.staff_id == staff_id
        )
    )
    exc = result.scalar_one_or_none()
    if exc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Schedule exception not found")
    return exc


async def delete_schedule_exception(db: AsyncSession, staff_id: uuid.UUID, exception_id: uuid.UUID) -> None:
    exc = await get_schedule_exception_or_404(db, staff_id, exception_id)
    await db.delete(exc)
    await db.commit()
