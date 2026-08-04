import uuid
from datetime import date as date_type
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import get_membership, get_or_create_client_membership, require_role
from app.models.enums import MembershipRole
from app.models.membership import OrganizationMembership
from app.schemas.availability import AvailabilityResponse
from app.schemas.schedule import (
    ScheduleExceptionCreate,
    ScheduleExceptionOut,
    WorkingHoursCreate,
    WorkingHoursOut,
    WorkingHoursUpdate,
)
from app.services import availability_service, schedule_service, staff_service

router = APIRouter(prefix="/organizations/{organization_id}/staff/{staff_id}", tags=["schedule"])


async def require_staff_schedule_access(
    organization_id: uuid.UUID,
    staff_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(get_membership),
) -> bool:
    """OWNER/ADMIN can manage any staff member's hours, unlimited. STAFF can
    only manage their own — and only that path is subject to the daily edit
    cap (see schedule_service.enforce_daily_edit_limit). Returns whether this
    is a self-service STAFF edit, so callers know whether to apply the cap."""
    if membership.role in (MembershipRole.OWNER, MembershipRole.ADMIN):
        return False
    if membership.role == MembershipRole.STAFF:
        own_staff_id = await staff_service.get_own_staff_id(db, membership)
        if own_staff_id == staff_id:
            return True
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized to manage this staff member's schedule"
    )


@router.post("/working-hours", response_model=WorkingHoursOut, status_code=status.HTTP_201_CREATED)
async def create_working_hours(
    organization_id: uuid.UUID,
    staff_id: uuid.UUID,
    data: WorkingHoursCreate,
    db: AsyncSession = Depends(get_db),
    is_self: bool = Depends(require_staff_schedule_access),
):
    await staff_service.get_staff_or_404(db, organization_id, staff_id)
    if is_self:
        await schedule_service.enforce_daily_edit_limit(db, staff_id)
    return await schedule_service.create_working_hours(db, staff_id, data)


@router.get("/working-hours", response_model=List[WorkingHoursOut])
async def list_working_hours(
    organization_id: uuid.UUID,
    staff_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(get_membership),
):
    await staff_service.get_staff_or_404(db, organization_id, staff_id)
    return await schedule_service.list_working_hours(db, staff_id)


@router.patch("/working-hours/{wh_id}", response_model=WorkingHoursOut)
async def update_working_hours(
    organization_id: uuid.UUID,
    staff_id: uuid.UUID,
    wh_id: uuid.UUID,
    data: WorkingHoursUpdate,
    db: AsyncSession = Depends(get_db),
    is_self: bool = Depends(require_staff_schedule_access),
):
    await staff_service.get_staff_or_404(db, organization_id, staff_id)
    if is_self:
        await schedule_service.enforce_daily_edit_limit(db, staff_id)
    return await schedule_service.update_working_hours(db, staff_id, wh_id, data)


@router.delete("/working-hours/{wh_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_working_hours(
    organization_id: uuid.UUID,
    staff_id: uuid.UUID,
    wh_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    is_self: bool = Depends(require_staff_schedule_access),
):
    await staff_service.get_staff_or_404(db, organization_id, staff_id)
    if is_self:
        await schedule_service.enforce_daily_edit_limit(db, staff_id)
    await schedule_service.delete_working_hours(db, staff_id, wh_id)


@router.post("/schedule-exceptions", response_model=ScheduleExceptionOut, status_code=status.HTTP_201_CREATED)
async def create_schedule_exception(
    organization_id: uuid.UUID,
    staff_id: uuid.UUID,
    data: ScheduleExceptionCreate,
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(require_role(MembershipRole.OWNER, MembershipRole.ADMIN)),
):
    await staff_service.get_staff_or_404(db, organization_id, staff_id)
    return await schedule_service.create_schedule_exception(db, staff_id, data)


@router.get("/schedule-exceptions", response_model=List[ScheduleExceptionOut])
async def list_schedule_exceptions(
    organization_id: uuid.UUID,
    staff_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(get_membership),
):
    await staff_service.get_staff_or_404(db, organization_id, staff_id)
    return await schedule_service.list_schedule_exceptions(db, staff_id)


@router.delete("/schedule-exceptions/{exception_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_schedule_exception(
    organization_id: uuid.UUID,
    staff_id: uuid.UUID,
    exception_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(require_role(MembershipRole.OWNER, MembershipRole.ADMIN)),
):
    await staff_service.get_staff_or_404(db, organization_id, staff_id)
    await schedule_service.delete_schedule_exception(db, staff_id, exception_id)


@router.get("/availability", response_model=AvailabilityResponse)
async def get_availability(
    organization_id: uuid.UUID,
    staff_id: uuid.UUID,
    service_id: uuid.UUID = Query(...),
    date: date_type = Query(...),
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(get_or_create_client_membership),
):
    slots = await availability_service.get_available_slots(db, organization_id, staff_id, service_id, date)
    return AvailabilityResponse(slots=slots)
