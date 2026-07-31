import uuid
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.booking import Booking
from app.models.branch import Branch
from app.models.enums import WaitlistStatus
from app.models.service import Service
from app.models.staff import StaffProfile
from app.models.user import User
from app.models.waitlist import WaitlistEntry
from app.schemas.waitlist import WaitlistCreate


async def join_waitlist(
    db: AsyncSession, organization_id: uuid.UUID, client: User, data: WaitlistCreate
) -> WaitlistEntry:
    result = await db.execute(
        select(Branch).where(Branch.id == data.branch_id, Branch.organization_id == organization_id)
    )
    if result.scalar_one_or_none() is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Branch not found")

    result = await db.execute(
        select(Service).where(Service.id == data.service_id, Service.organization_id == organization_id)
    )
    if result.scalar_one_or_none() is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Service not found")

    if data.staff_id is not None:
        result = await db.execute(
            select(StaffProfile).where(StaffProfile.id == data.staff_id, StaffProfile.branch_id == data.branch_id)
        )
        if result.scalar_one_or_none() is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Staff member not found at this branch")

    entry = WaitlistEntry(
        organization_id=organization_id,
        branch_id=data.branch_id,
        service_id=data.service_id,
        staff_id=data.staff_id,
        client_id=client.id,
        date=data.date,
    )
    db.add(entry)
    await db.commit()
    await db.refresh(entry)
    return entry


async def list_waitlist_for_org(db: AsyncSession, organization_id: uuid.UUID) -> list[WaitlistEntry]:
    result = await db.execute(
        select(WaitlistEntry)
        .where(WaitlistEntry.organization_id == organization_id)
        .order_by(WaitlistEntry.created_at)
    )
    return list(result.scalars().all())


async def list_waitlist_for_client(
    db: AsyncSession, organization_id: uuid.UUID, client_id: uuid.UUID
) -> list[WaitlistEntry]:
    result = await db.execute(
        select(WaitlistEntry)
        .where(WaitlistEntry.organization_id == organization_id, WaitlistEntry.client_id == client_id)
        .order_by(WaitlistEntry.created_at)
    )
    return list(result.scalars().all())


async def get_entry_or_404(db: AsyncSession, organization_id: uuid.UUID, entry_id: uuid.UUID) -> WaitlistEntry:
    result = await db.execute(
        select(WaitlistEntry).where(WaitlistEntry.id == entry_id, WaitlistEntry.organization_id == organization_id)
    )
    entry = result.scalar_one_or_none()
    if entry is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Waitlist entry not found")
    return entry


async def leave_waitlist(db: AsyncSession, organization_id: uuid.UUID, entry_id: uuid.UUID) -> None:
    entry = await get_entry_or_404(db, organization_id, entry_id)
    entry.status = WaitlistStatus.CANCELLED
    await db.commit()


async def mark_converted_if_matching(db: AsyncSession, booking: Booking) -> None:
    """Called right after a booking is created: if the client had a WAITING or
    NOTIFIED entry for this exact branch/service/date, mark it converted so it
    stops showing up as an open waitlist request."""
    branch = await db.get(Branch, booking.branch_id)
    local_date = booking.start_time.astimezone(ZoneInfo(branch.timezone)).date() if branch else booking.start_time.date()

    result = await db.execute(
        select(WaitlistEntry).where(
            WaitlistEntry.organization_id == booking.organization_id,
            WaitlistEntry.branch_id == booking.branch_id,
            WaitlistEntry.service_id == booking.service_id,
            WaitlistEntry.client_id == booking.client_id,
            WaitlistEntry.date == local_date,
            WaitlistEntry.status.in_([WaitlistStatus.WAITING, WaitlistStatus.NOTIFIED]),
        )
    )
    for entry in result.scalars().all():
        entry.status = WaitlistStatus.CONVERTED
    await db.commit()


async def find_and_notify_match(db: AsyncSession, booking: Booking) -> WaitlistEntry | None:
    """Called after a booking is cancelled: finds the earliest-joined WAITING
    entry matching the freed slot's branch/service/date and (if specified)
    exact staff, marks it NOTIFIED, and returns it so the caller can email
    the client that a slot opened up."""
    branch = await db.get(Branch, booking.branch_id)
    local_date = booking.start_time.astimezone(ZoneInfo(branch.timezone)).date() if branch else booking.start_time.date()

    result = await db.execute(
        select(WaitlistEntry)
        .where(
            WaitlistEntry.organization_id == booking.organization_id,
            WaitlistEntry.branch_id == booking.branch_id,
            WaitlistEntry.service_id == booking.service_id,
            WaitlistEntry.date == local_date,
            WaitlistEntry.status == WaitlistStatus.WAITING,
        )
        .order_by(WaitlistEntry.created_at)
    )
    candidates = list(result.scalars().all())
    match = next((e for e in candidates if e.staff_id in (None, booking.staff_id)), None)
    if match is None:
        return None

    match.status = WaitlistStatus.NOTIFIED
    match.notified_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(match)
    return match
