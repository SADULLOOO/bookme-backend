import uuid
from typing import List

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import get_current_user, get_membership, get_or_create_client_membership
from app.models.enums import MembershipRole
from app.models.membership import OrganizationMembership
from app.models.user import User
from app.schemas.waitlist import WaitlistCreate, WaitlistOut
from app.services import waitlist_service

router = APIRouter(prefix="/organizations/{organization_id}/waitlist", tags=["waitlist"])


@router.post("", response_model=WaitlistOut, status_code=status.HTTP_201_CREATED)
async def join_waitlist(
    organization_id: uuid.UUID,
    data: WaitlistCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(get_or_create_client_membership),
):
    return await waitlist_service.join_waitlist(db, organization_id, current_user, data)


@router.get("", response_model=List[WaitlistOut])
async def list_waitlist(
    organization_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(get_membership),
):
    if membership.role in (MembershipRole.OWNER, MembershipRole.ADMIN, MembershipRole.STAFF):
        return await waitlist_service.list_waitlist_for_org(db, organization_id)
    return await waitlist_service.list_waitlist_for_client(db, organization_id, current_user.id)


@router.delete("/{entry_id}", status_code=status.HTTP_204_NO_CONTENT)
async def leave_waitlist(
    organization_id: uuid.UUID,
    entry_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(get_membership),
):
    entry = await waitlist_service.get_entry_or_404(db, organization_id, entry_id)
    is_owner_or_admin = membership.role in (MembershipRole.OWNER, MembershipRole.ADMIN)
    if not (is_owner_or_admin or entry.client_id == current_user.id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized")
    await waitlist_service.leave_waitlist(db, organization_id, entry_id)
