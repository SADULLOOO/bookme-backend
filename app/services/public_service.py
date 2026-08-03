import uuid
from typing import Sequence

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.branch import Branch
from app.models.membership import OrganizationMembership
from app.models.organization import Organization
from app.models.service import Service
from app.models.staff import StaffProfile, StaffService
from app.models.user import User


async def get_public_organization(db: AsyncSession, slug: str) -> Organization:
    result = await db.execute(
        select(Organization).where(Organization.slug == slug, Organization.is_active.is_(True))
    )
    organization = result.scalar_one_or_none()
    if organization is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Organization not found")
    return organization


async def list_public_branches(db: AsyncSession, organization_id: uuid.UUID) -> list[Branch]:
    result = await db.execute(
        select(Branch).where(Branch.organization_id == organization_id, Branch.is_active.is_(True))
    )
    return list(result.scalars().all())


async def list_public_services(
    db: AsyncSession, organization_id: uuid.UUID, branch_id: uuid.UUID | None = None
) -> list[Service]:
    stmt = select(Service).where(Service.organization_id == organization_id, Service.is_active.is_(True))
    if branch_id is not None:
        stmt = stmt.where(Service.branch_id == branch_id)
    result = await db.execute(stmt)
    return list(result.scalars().all())


async def list_public_staff(
    db: AsyncSession, organization_id: uuid.UUID, branch_id: uuid.UUID | None = None
) -> list[tuple[StaffProfile, User]]:
    stmt = (
        select(StaffProfile, User)
        .join(OrganizationMembership, StaffProfile.membership_id == OrganizationMembership.id)
        .join(User, OrganizationMembership.user_id == User.id)
        .where(OrganizationMembership.organization_id == organization_id, OrganizationMembership.is_active.is_(True))
    )
    if branch_id is not None:
        stmt = stmt.where(StaffProfile.branch_id == branch_id)
    result = await db.execute(stmt)
    return [(row[0], row[1]) for row in result.all()]


async def get_staff_services_map(
    db: AsyncSession, staff_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, list[dict]]:
    """Services each staff member can perform, with per-staff price/duration
    overrides applied — what the public booking flow needs to skip a separate
    'pick a service' screen and show bookable services right on the staff card."""
    if not staff_ids:
        return {}
    result = await db.execute(
        select(StaffService, Service)
        .join(Service, StaffService.service_id == Service.id)
        .where(StaffService.staff_id.in_(staff_ids), Service.is_active.is_(True))
        .order_by(Service.name)
    )
    out: dict[uuid.UUID, list[dict]] = {}
    for link, service in result.all():
        out.setdefault(link.staff_id, []).append(
            {
                "id": service.id,
                "name": service.name,
                "duration_minutes": link.duration_override_minutes or service.duration_minutes,
                "price": link.price_override if link.price_override is not None else service.price,
                "deposit_amount": service.deposit_amount,
            }
        )
    return out


async def search_organizations(
    db: AsyncSession, q: str | None, business_type: str | None, limit: int, offset: int
) -> list[Organization]:
    stmt = select(Organization).where(Organization.is_active.is_(True))
    if q:
        stmt = stmt.where(Organization.name.ilike(f"%{q}%"))
    if business_type:
        stmt = stmt.where(Organization.business_type.ilike(business_type))
    stmt = stmt.order_by(Organization.name).limit(limit).offset(offset)
    result = await db.execute(stmt)
    return list(result.scalars().all())


async def get_primary_branch_locations(
    db: AsyncSession, organization_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, str | None]:
    if not organization_ids:
        return {}
    result = await db.execute(
        select(Branch.organization_id, Branch.address)
        .where(Branch.organization_id.in_(organization_ids), Branch.is_active.is_(True))
        .order_by(Branch.created_at)
    )
    locations: dict[uuid.UUID, str | None] = {}
    for org_id, address in result.all():
        locations.setdefault(org_id, address)
    return locations
