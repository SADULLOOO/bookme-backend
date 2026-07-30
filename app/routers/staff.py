import uuid
from typing import List

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import get_membership, require_role
from app.models.enums import MembershipRole
from app.models.membership import OrganizationMembership
from app.models.staff import StaffProfile
from app.models.user import User
from app.schemas.staff import StaffCreate, StaffOut, StaffServiceAssign, StaffServiceOut, StaffUpdate
from app.services import staff_service

router = APIRouter(prefix="/organizations/{organization_id}/staff", tags=["staff"])


def _to_staff_out(staff: StaffProfile, user: User) -> StaffOut:
    return StaffOut(
        id=staff.id,
        membership_id=staff.membership_id,
        branch_id=staff.branch_id,
        title=staff.title,
        bio=staff.bio,
        avatar_url=staff.avatar_url,
        calendar_color=staff.calendar_color,
        created_at=staff.created_at,
        full_name=user.full_name,
        email=user.email,
    )


@router.post("", response_model=StaffOut, status_code=status.HTTP_201_CREATED)
async def create_staff(
    organization_id: uuid.UUID,
    data: StaffCreate,
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(require_role(MembershipRole.OWNER, MembershipRole.ADMIN)),
):
    staff, user = await staff_service.create_staff(db, organization_id, data)
    return _to_staff_out(staff, user)


@router.get("", response_model=List[StaffOut])
async def list_staff(
    organization_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(get_membership),
):
    rows = await staff_service.list_staff(db, organization_id)
    return [_to_staff_out(staff, user) for staff, user in rows]


@router.get("/{staff_id}", response_model=StaffOut)
async def get_staff(
    organization_id: uuid.UUID,
    staff_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(get_membership),
):
    staff, user = await staff_service.get_staff_or_404(db, organization_id, staff_id)
    return _to_staff_out(staff, user)


@router.patch("/{staff_id}", response_model=StaffOut)
async def update_staff(
    organization_id: uuid.UUID,
    staff_id: uuid.UUID,
    data: StaffUpdate,
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(require_role(MembershipRole.OWNER, MembershipRole.ADMIN)),
):
    staff, user = await staff_service.update_staff(db, organization_id, staff_id, data)
    return _to_staff_out(staff, user)


@router.delete("/{staff_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_staff(
    organization_id: uuid.UUID,
    staff_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(require_role(MembershipRole.OWNER, MembershipRole.ADMIN)),
):
    await staff_service.remove_staff(db, organization_id, staff_id)


@router.post("/{staff_id}/services/{service_id}", response_model=StaffServiceOut, status_code=status.HTTP_201_CREATED)
async def assign_service(
    organization_id: uuid.UUID,
    staff_id: uuid.UUID,
    service_id: uuid.UUID,
    data: StaffServiceAssign,
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(require_role(MembershipRole.OWNER, MembershipRole.ADMIN)),
):
    return await staff_service.assign_service(db, organization_id, staff_id, service_id, data)


@router.get("/{staff_id}/services", response_model=List[StaffServiceOut])
async def list_staff_services(
    organization_id: uuid.UUID,
    staff_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(get_membership),
):
    return await staff_service.list_staff_services(db, organization_id, staff_id)


@router.delete("/{staff_id}/services/{service_id}", status_code=status.HTTP_204_NO_CONTENT)
async def unassign_service(
    organization_id: uuid.UUID,
    staff_id: uuid.UUID,
    service_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(require_role(MembershipRole.OWNER, MembershipRole.ADMIN)),
):
    await staff_service.unassign_service(db, organization_id, staff_id, service_id)
