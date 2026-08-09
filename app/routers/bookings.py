import uuid
from typing import List

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import get_current_user, get_membership, get_or_create_client_membership, require_role
from app.core.rate_limit import limiter
from app.models.enums import BookingStatus, MembershipRole
from app.models.membership import OrganizationMembership
from app.models.user import User
from app.schemas.booking import (
    BookingCancel,
    BookingCreate,
    BookingOut,
    FailedOccurrence,
    MyBookingOut,
    RecurringBookingCreate,
    RecurringBookingResult,
)
from app.schemas.risk import NoShowRiskOut
from app.services import booking_service, notification_service, risk_service, staff_service

router = APIRouter(prefix="/organizations/{organization_id}/bookings", tags=["bookings"])
# Not org-scoped like the router above — "everything I've booked as a
# customer" spans every business on the platform, independent of whatever
# role the caller separately holds at any one of them.
my_bookings_router = APIRouter(prefix="/bookings", tags=["bookings"])


@my_bookings_router.get("/mine", response_model=List[MyBookingOut])
async def list_my_bookings(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    rows = await booking_service.list_bookings_for_client_everywhere(db, current_user.id)
    return [
        MyBookingOut(
            **BookingOut.model_validate(booking, from_attributes=True).model_dump(),
            organization_name=org.name,
            organization_slug=org.slug,
        )
        for booking, org in rows
    ]


@router.post("", response_model=BookingOut, status_code=status.HTTP_201_CREATED)
@limiter.limit("20/minute")
async def create_booking(
    request: Request,
    organization_id: uuid.UUID,
    data: BookingCreate,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(get_or_create_client_membership),
):
    booking, client_secret = await booking_service.create_booking(db, organization_id, current_user, data)
    if booking.status == BookingStatus.CONFIRMED:
        background_tasks.add_task(notification_service.notify_booking_created, booking.id)
    response = BookingOut.model_validate(booking)
    response.payment_client_secret = client_secret
    return response


@router.post("/recurring", response_model=RecurringBookingResult, status_code=status.HTTP_201_CREATED)
@limiter.limit("5/minute")
async def create_recurring_booking(
    request: Request,
    organization_id: uuid.UUID,
    data: RecurringBookingCreate,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(get_or_create_client_membership),
):
    series_id, created, failed = await booking_service.create_recurring_bookings(
        db, organization_id, current_user, data
    )
    for booking in created:
        background_tasks.add_task(notification_service.notify_booking_created, booking.id)
    return RecurringBookingResult(
        series_id=series_id,
        created=created,
        failed=[FailedOccurrence(**f) for f in failed],
    )


@router.get("", response_model=List[BookingOut])
async def list_bookings(
    organization_id: uuid.UUID,
    staff_id: uuid.UUID | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(get_membership),
):
    if membership.role == MembershipRole.STAFF:
        # Staff can only ever see their own bookings — force-scope regardless
        # of any client-supplied staff_id, so one staff member can't read
        # another's schedule by editing the query string.
        own_staff_id = await staff_service.get_own_staff_id(db, membership)
        if own_staff_id is None:
            return []
        return await booking_service.list_bookings_for_org(db, organization_id, own_staff_id)
    if membership.role in (MembershipRole.OWNER, MembershipRole.ADMIN):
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


@router.get("/{booking_id}/risk", response_model=NoShowRiskOut)
async def get_booking_no_show_risk(
    organization_id: uuid.UUID,
    booking_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(
        require_role(MembershipRole.OWNER, MembershipRole.ADMIN, MembershipRole.STAFF)
    ),
):
    booking = await booking_service.get_booking_or_404(db, organization_id, booking_id)
    risk = await risk_service.get_client_no_show_risk(db, organization_id, booking.client_id)
    return NoShowRiskOut(
        client_id=booking.client_id,
        score=risk.score,
        label=risk.label,
        total_past_bookings=risk.total_past_bookings,
        no_show_count=risk.no_show_count,
        cancelled_count=risk.cancelled_count,
    )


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


@router.post("/{booking_id}/complete", response_model=BookingOut)
async def complete_booking(
    organization_id: uuid.UUID,
    booking_id: uuid.UUID,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(
        require_role(MembershipRole.OWNER, MembershipRole.ADMIN, MembershipRole.STAFF)
    ),
):
    completed = await booking_service.complete_booking(db, organization_id, booking_id)
    background_tasks.add_task(notification_service.notify_booking_completed, completed.id)
    return completed


@router.post("/series/{series_id}/cancel", response_model=List[BookingOut])
async def cancel_series(
    organization_id: uuid.UUID,
    series_id: uuid.UUID,
    data: BookingCancel,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(get_membership),
):
    pending = await booking_service.list_cancellable_series_bookings(db, organization_id, series_id)
    if not pending:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No cancellable bookings in this series")
    is_owner_or_admin = membership.role in (MembershipRole.OWNER, MembershipRole.ADMIN)
    if not is_owner_or_admin and any(b.client_id != current_user.id for b in pending):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized to cancel this series")

    cancelled = await booking_service.cancel_series(db, organization_id, series_id, data.reason)
    for booking in cancelled:
        background_tasks.add_task(notification_service.notify_booking_cancelled, booking.id, data.reason)
    return cancelled
