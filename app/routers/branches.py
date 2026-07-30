import uuid
from typing import List

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import get_membership, require_role
from app.models.enums import MembershipRole
from app.models.membership import OrganizationMembership
from app.schemas.branch import BranchCreate, BranchOut, BranchUpdate
from app.services import branch_service, organization_service

router = APIRouter(prefix="/organizations/{organization_id}/branches", tags=["branches"])


@router.post("", response_model=BranchOut, status_code=status.HTTP_201_CREATED)
async def create_branch(
    organization_id: uuid.UUID,
    data: BranchCreate,
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(require_role(MembershipRole.OWNER, MembershipRole.ADMIN)),
):
    organization = await organization_service.get_organization_or_404(db, organization_id)
    return await branch_service.create_branch(db, organization, data)


@router.get("", response_model=List[BranchOut])
async def list_branches(
    organization_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(get_membership),
):
    return await branch_service.list_branches(db, organization_id)


@router.get("/{branch_id}", response_model=BranchOut)
async def get_branch(
    organization_id: uuid.UUID,
    branch_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(get_membership),
):
    return await branch_service.get_branch_or_404(db, organization_id, branch_id)


@router.patch("/{branch_id}", response_model=BranchOut)
async def update_branch(
    organization_id: uuid.UUID,
    branch_id: uuid.UUID,
    data: BranchUpdate,
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(require_role(MembershipRole.OWNER, MembershipRole.ADMIN)),
):
    return await branch_service.update_branch(db, organization_id, branch_id, data)


@router.delete("/{branch_id}", status_code=status.HTTP_204_NO_CONTENT)
async def deactivate_branch(
    organization_id: uuid.UUID,
    branch_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(require_role(MembershipRole.OWNER, MembershipRole.ADMIN)),
):
    await branch_service.deactivate_branch(db, organization_id, branch_id)
