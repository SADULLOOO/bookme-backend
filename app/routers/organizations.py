import uuid
from typing import List

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import get_current_user, get_membership, require_role
from app.models.enums import MembershipRole
from app.models.membership import OrganizationMembership
from app.models.user import User
from app.schemas.organization import OrganizationCreate, OrganizationOut, OrganizationUpdate, OrganizationWithRoleOut
from app.services import organization_service

router = APIRouter(prefix="/organizations", tags=["organizations"])


@router.post("", response_model=OrganizationOut, status_code=status.HTTP_201_CREATED)
async def create_organization(
    data: OrganizationCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await organization_service.create_organization(db, data, current_user)


@router.get("", response_model=List[OrganizationWithRoleOut])
async def list_my_organizations(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    rows = await organization_service.list_user_organizations(db, current_user)
    return [
        OrganizationWithRoleOut(**OrganizationOut.model_validate(org).model_dump(), role=role, staff_id=staff_id)
        for org, role, staff_id in rows
    ]


@router.get("/{organization_id}", response_model=OrganizationOut)
async def get_organization(
    organization_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(get_membership),
):
    return await organization_service.get_organization_or_404(db, organization_id)


@router.patch("/{organization_id}", response_model=OrganizationOut)
async def update_organization(
    organization_id: uuid.UUID,
    data: OrganizationUpdate,
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(require_role(MembershipRole.OWNER, MembershipRole.ADMIN)),
):
    return await organization_service.update_organization(db, organization_id, data)


@router.delete("/{organization_id}", status_code=status.HTTP_204_NO_CONTENT)
async def deactivate_organization(
    organization_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(require_role(MembershipRole.OWNER)),
):
    await organization_service.deactivate_organization(db, organization_id)
