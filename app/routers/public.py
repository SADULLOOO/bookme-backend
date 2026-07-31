import uuid
from typing import List

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.rate_limit import limiter
from app.schemas.branch import BranchOut
from app.schemas.organization import OrganizationOut
from app.schemas.public import PublicStaffOut
from app.schemas.service import ServiceOut
from app.services import public_service

router = APIRouter(prefix="/public/organizations", tags=["public"])


@router.get("/{slug}", response_model=OrganizationOut)
@limiter.limit("60/minute")
async def get_organization(request: Request, slug: str, db: AsyncSession = Depends(get_db)):
    return await public_service.get_public_organization(db, slug)


@router.get("/{slug}/branches", response_model=List[BranchOut])
@limiter.limit("60/minute")
async def list_branches(request: Request, slug: str, db: AsyncSession = Depends(get_db)):
    organization = await public_service.get_public_organization(db, slug)
    return await public_service.list_public_branches(db, organization.id)


@router.get("/{slug}/services", response_model=List[ServiceOut])
@limiter.limit("60/minute")
async def list_services(
    request: Request, slug: str, branch_id: uuid.UUID | None = Query(default=None), db: AsyncSession = Depends(get_db)
):
    organization = await public_service.get_public_organization(db, slug)
    return await public_service.list_public_services(db, organization.id, branch_id)


@router.get("/{slug}/staff", response_model=List[PublicStaffOut])
@limiter.limit("60/minute")
async def list_staff(
    request: Request, slug: str, branch_id: uuid.UUID | None = Query(default=None), db: AsyncSession = Depends(get_db)
):
    organization = await public_service.get_public_organization(db, slug)
    rows = await public_service.list_public_staff(db, organization.id, branch_id)
    return [
        PublicStaffOut(
            id=staff.id,
            branch_id=staff.branch_id,
            title=staff.title,
            bio=staff.bio,
            avatar_url=staff.avatar_url,
            calendar_color=staff.calendar_color,
            full_name=user.full_name,
        )
        for staff, user in rows
    ]
