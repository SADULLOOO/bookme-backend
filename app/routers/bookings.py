import uuid
from typing import List

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import get_current_user, get_membership, get_or_create_client_membership
from app.models.enums import MembershipRole
from app.models.membership import OrganizationMembership
from app.models.user import User
from app.schemas.booking import BookingCancel, BookingCreate, BookingOut
from app.services import booking_service, notification_service

router = APIRouter(prefix="/organizations/{organization_id}/bookings", tags=["bookings"])


@router.post("", response_model=BookingOut, status_code=status.HTTP_201_CREATED)
async def create_booking(
    organization_id: uuid.UUID,
    data: BookingCreate,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(get_or_create_client_membership),
):
    booking = await booking_service.create_booking(db, organization_id, current_user, data)
    background_tasks.add_task(notification_service.notify_booking_created, booking.id)
    return booking


@router.get("", response_model=List[BookingOut])
async def list_bookings(
    organization_id: uuid.UUID,
    staff_id: uuid.UUID | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(get_membership),
):
    if membership.role in (MembershipRole.OWNER, MembershipRole.ADMIN, MembershipRole.STAFF):
        return await booking_service.list_bookings_for_org(db, organization_id, staff_id)
    return await booking_service.list_bookings_for_client(db, organization_id, current_user.id)


@router.get("/{booking_id}", response_model=BookingOut)
async def get_booking(
    organization_id: uuid.UUID,
    booking_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(get_membership),
):
    booking = await booking_service.get_booking_or_404(db, organization_id, booking_id)
    if membership.role == MembershipRole.CLIENT and booking.client_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not your booking")
    return booking


@router.post("/{booking_id}/cancel", response_model=BookingOut)
async def cancel_booking(
    organization_id: uuid.UUID,
    booking_id: uuid.UUID,
    data: BookingCancel,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(get_membership),
):
    booking = await booking_service.get_booking_or_404(db, organization_id, booking_id)
    is_owner_or_admin = membership.role in (MembershipRole.OWNER, MembershipRole.ADMIN)
    is_own_booking = booking.client_id == current_user.id
    if not (is_owner_or_admin or is_own_booking):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized to cancel this booking")
    cancelled = await booking_service.cancel_booking(db, organization_id, booking_id, data.reason)
    background_tasks.add_task(notification_service.notify_booking_cancelled, cancelled.id, data.reason)
    return cancelled
