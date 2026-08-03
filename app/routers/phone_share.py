import uuid
from typing import List

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import get_current_user, require_role
from app.models.enums import MembershipRole
from app.models.membership import OrganizationMembership
from app.models.user import User
from app.schemas.phone_share import (
    ClientPhoneOut,
    PhoneShareRequestCreate,
    PhoneShareRequestOut,
    PhoneShareRespond,
)
from app.services import phone_share_service, staff_service

# Org-scoped: staff requesting a client's number, and reading their own
# outstanding requests / an approved client's phone.
org_router = APIRouter(prefix="/organizations/{organization_id}", tags=["phone-share"])

# Global: the client's side of responding to a request — not org-scoped
# because a client answers from their own notification bell, not a
# business's dashboard.
router = APIRouter(prefix="/phone-requests", tags=["phone-share"])


async def _require_own_staff_id(db: AsyncSession, membership: OrganizationMembership) -> uuid.UUID:
    staff_id = await staff_service.get_own_staff_id(db, membership)
    if staff_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not a staff member of this organization")
    return staff_id


@org_router.post("/phone-requests", response_model=PhoneShareRequestOut, status_code=status.HTTP_201_CREATED)
async def create_phone_request(
    organization_id: uuid.UUID,
    data: PhoneShareRequestCreate,
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(require_role(MembershipRole.STAFF)),
):
    staff_id = await _require_own_staff_id(db, membership)
    return await phone_share_service.request_phone_share(db, organization_id, staff_id, data.booking_id)


@org_router.get("/phone-requests", response_model=List[PhoneShareRequestOut])
async def list_phone_requests(
    organization_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(require_role(MembershipRole.STAFF)),
):
    staff_id = await _require_own_staff_id(db, membership)
    return await phone_share_service.list_my_outgoing_requests(db, organization_id, staff_id)


@org_router.get("/clients/{client_id}/phone", response_model=ClientPhoneOut)
async def get_client_phone(
    organization_id: uuid.UUID,
    client_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(require_role(MembershipRole.STAFF)),
):
    staff_id = await _require_own_staff_id(db, membership)
    return await phone_share_service.get_client_phone(db, organization_id, staff_id, client_id)


@router.get("/mine", response_model=List[PhoneShareRequestOut])
async def list_my_pending_requests(
    current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    return await phone_share_service.list_my_pending_requests(db, current_user.id)


@router.post("/{request_id}/respond", response_model=PhoneShareRequestOut)
async def respond_to_phone_request(
    request_id: uuid.UUID,
    data: PhoneShareRespond,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await phone_share_service.respond_to_request(db, request_id, current_user.id, data.approve)
