import uuid

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.branch import Branch
from app.models.membership import OrganizationMembership
from app.models.organization import Organization
from app.models.service import Service
from app.models.staff import StaffProfile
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
