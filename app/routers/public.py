import uuid
from typing import List

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.rate_limit import limiter
from app.schemas.branch import BranchOut
from app.schemas.organization import OrganizationOut
from app.schemas.public import PublicOrganizationSummary, PublicStaffOut
from app.schemas.service import ServiceOut
from app.services import public_service, review_service

router = APIRouter(prefix="/public/organizations", tags=["public"])


@router.get("", response_model=List[PublicOrganizationSummary])
@limiter.limit("60/minute")
async def search_organizations(
    request: Request,
    q: str | None = Query(default=None, min_length=1, max_length=100),
    business_type: str | None = Query(default=None, max_length=100),
    limit: int = Query(default=20, ge=1, le=50),
    offset: int = Query(default=0, ge=0),
    db: AsyncSession = Depends(get_db),
):
    organizations = await public_service.search_organizations(db, q, business_type, limit, offset)
    org_ids = [org.id for org in organizations]
    ratings = await review_service.get_org_rating_summaries(db, org_ids)
    locations = await public_service.get_primary_branch_locations(db, org_ids)
    return [
        PublicOrganizationSummary(
            id=org.id,
            name=org.name,
            slug=org.slug,
            business_type=org.business_type,
            location=locations.get(org.id),
            average_rating=ratings.get(org.id, (None, 0))[0],
            review_count=ratings.get(org.id, (None, 0))[1],
        )
        for org in organizations
    ]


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
    staff_ids = [staff.id for staff, _ in rows]
    services_map = await public_service.get_staff_services_map(db, staff_ids)
    ratings = await review_service.get_staff_rating_summaries(db, staff_ids)
    return [
        PublicStaffOut(
            id=staff.id,
            branch_id=staff.branch_id,
            title=staff.title,
            bio=staff.bio,
            avatar_url=staff.avatar_url,
            calendar_color=staff.calendar_color,
            full_name=user.full_name,
            average_rating=ratings.get(staff.id, (None, 0))[0],
            review_count=ratings.get(staff.id, (None, 0))[1],
            services=services_map.get(staff.id, []),
        )
        for staff, user in rows
    ]
