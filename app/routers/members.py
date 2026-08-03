import uuid
from typing import List

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import require_role
from app.models.enums import MembershipRole
from app.models.membership import OrganizationMembership
from app.models.user import User
from app.schemas.member import MemberOut, MemberRoleUpdate
from app.services import member_service

router = APIRouter(prefix="/organizations/{organization_id}/members", tags=["members"])


def _to_member_out(membership: OrganizationMembership, user: User) -> MemberOut:
    return MemberOut(
        id=membership.id,
        user_id=user.id,
        role=membership.role,
        is_active=membership.is_active,
        full_name=user.full_name,
        email=user.email,
        joined_at=membership.created_at,
    )


@router.get("", response_model=List[MemberOut])
async def list_members(
    organization_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(require_role(MembershipRole.OWNER, MembershipRole.ADMIN)),
):
    rows = await member_service.list_members(db, organization_id)
    return [_to_member_out(m, u) for m, u in rows]


@router.patch("/{membership_id}", response_model=MemberOut)
async def update_member_role(
    organization_id: uuid.UUID,
    membership_id: uuid.UUID,
    data: MemberRoleUpdate,
    db: AsyncSession = Depends(get_db),
    actor: OrganizationMembership = Depends(require_role(MembershipRole.OWNER, MembershipRole.ADMIN)),
):
    membership, user = await member_service.update_member_role(db, organization_id, membership_id, data.role, actor)
    return _to_member_out(membership, user)


@router.delete("/{membership_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_member(
    organization_id: uuid.UUID,
    membership_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    # Soft-delete — an admin can manage members but only an owner can remove
    # (or restore, or permanently delete) one.
    actor: OrganizationMembership = Depends(require_role(MembershipRole.OWNER)),
):
    await member_service.remove_member(db, organization_id, membership_id, actor)


@router.post("/{membership_id}/restore", response_model=MemberOut)
async def restore_member(
    organization_id: uuid.UUID,
    membership_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    actor: OrganizationMembership = Depends(require_role(MembershipRole.OWNER)),
):
    membership, user = await member_service.restore_member(db, organization_id, membership_id, actor)
    return _to_member_out(membership, user)


@router.delete("/{membership_id}/permanent", status_code=status.HTTP_204_NO_CONTENT)
async def permanently_delete_member(
    organization_id: uuid.UUID,
    membership_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    actor: OrganizationMembership = Depends(require_role(MembershipRole.OWNER)),
):
    await member_service.permanently_delete_member(db, organization_id, membership_id)
