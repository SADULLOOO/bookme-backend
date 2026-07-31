import uuid
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.booking import Booking
from app.models.branch import Branch
from app.models.enums import BookingStatus
from app.models.service import Service
from app.models.staff import StaffProfile, StaffService
from app.models.user import User
from app.schemas.booking import BookingCreate


async def create_booking(
    db: AsyncSession, organization_id: uuid.UUID, client: User, data: BookingCreate
) -> Booking:
    result = await db.execute(
        select(Branch).where(Branch.id == data.branch_id, Branch.organization_id == organization_id)
    )
    if result.scalar_one_or_none() is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Branch not found")

    result = await db.execute(
        select(Service).where(Service.id == data.service_id, Service.organization_id == organization_id)
    )
    service = result.scalar_one_or_none()
    if service is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Service not found")

    result = await db.execute(select(StaffProfile).where(StaffProfile.id == data.staff_id))
    staff = result.scalar_one_or_none()
    if staff is None or staff.branch_id != data.branch_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Staff member not found at this branch")

    result = await db.execute(
        select(StaffService).where(
            StaffService.staff_id == data.staff_id, StaffService.service_id == data.service_id
        )
    )
    assignment = result.scalar_one_or_none()
    if assignment is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="This staff member does not perform this service"
        )

    if data.start_time <= datetime.now(timezone.utc):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Start time must be in the future")

    duration_minutes = assignment.duration_override_minutes or service.duration_minutes
    end_time = data.start_time + timedelta(minutes=duration_minutes)
    buffer_before = service.buffer_before_minutes
    buffer_after = service.buffer_after_minutes

    booking = Booking(
        organization_id=organization_id,
        branch_id=data.branch_id,
        service_id=data.service_id,
        staff_id=data.staff_id,
        client_id=client.id,
        start_time=data.start_time,
        end_time=end_time,
        buffer_before_minutes=buffer_before,
        buffer_after_minutes=buffer_after,
        blocked_start=data.start_time - timedelta(minutes=buffer_before),
        blocked_end=end_time + timedelta(minutes=buffer_after),
        notes=data.notes,
        status=BookingStatus.CONFIRMED,
    )
    db.add(booking)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This time slot is no longer available")
    await db.refresh(booking)
    return booking


async def list_bookings_for_client(
    db: AsyncSession, organization_id: uuid.UUID, client_id: uuid.UUID
) -> list[Booking]:
    result = await db.execute(
        select(Booking)
        .where(Booking.organization_id == organization_id, Booking.client_id == client_id)
        .order_by(Booking.start_time)
    )
    return list(result.scalars().all())


async def list_bookings_for_org(
    db: AsyncSession, organization_id: uuid.UUID, staff_id: uuid.UUID | None = None
) -> list[Booking]:
    stmt = select(Booking).where(Booking.organization_id == organization_id)
    if staff_id is not None:
        stmt = stmt.where(Booking.staff_id == staff_id)
    stmt = stmt.order_by(Booking.start_time)
    result = await db.execute(stmt)
    return list(result.scalars().all())


async def get_booking_or_404(db: AsyncSession, organization_id: uuid.UUID, booking_id: uuid.UUID) -> Booking:
    result = await db.execute(
        select(Booking).where(Booking.id == booking_id, Booking.organization_id == organization_id)
    )
    booking = result.scalar_one_or_none()
    if booking is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking not found")
    return booking


async def cancel_booking(
    db: AsyncSession, organization_id: uuid.UUID, booking_id: uuid.UUID, reason: str | None
) -> Booking:
    booking = await get_booking_or_404(db, organization_id, booking_id)
    if booking.status in (BookingStatus.CANCELLED, BookingStatus.COMPLETED, BookingStatus.NO_SHOW):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Booking cannot be cancelled")
    booking.status = BookingStatus.CANCELLED
    booking.cancellation_reason = reason
    booking.cancelled_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(booking)
    return booking
