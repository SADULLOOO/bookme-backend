import re
import uuid

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.branch import Branch
from app.models.enums import MembershipRole
from app.models.membership import OrganizationMembership
from app.models.organization import Organization
from app.models.staff import StaffProfile
from app.models.user import User
from app.schemas.organization import OrganizationCreate, OrganizationUpdate


def _slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return slug or "org"


async def _generate_unique_slug(db: AsyncSession, base_slug: str) -> str:
    slug = base_slug
    suffix = 1
    while True:
        result = await db.execute(select(Organization.id).where(Organization.slug == slug))
        if result.scalar_one_or_none() is None:
            return slug
        suffix += 1
        slug = f"{base_slug}-{suffix}"


async def create_organization(db: AsyncSession, data: OrganizationCreate, owner: User) -> Organization:
    if data.slug:
        existing = await db.execute(select(Organization.id).where(Organization.slug == data.slug))
        if existing.scalar_one_or_none() is not None:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Slug already taken")
        slug = data.slug
    else:
        slug = await _generate_unique_slug(db, _slugify(data.name))

    organization = Organization(
        name=data.name,
        slug=slug,
        business_type=data.business_type,
        timezone=data.timezone,
        contact_email=data.contact_email,
        contact_phone=data.contact_phone,
    )
    db.add(organization)
    await db.flush()

    db.add(OrganizationMembership(user_id=owner.id, organization_id=organization.id, role=MembershipRole.OWNER))
    # Every organization needs at least one branch before staff, services, or
    # bookings can attach to it — without this, a brand-new owner has no way
    # to add employees at all (the branch picker has nothing to show).
    db.add(
        Branch(
            organization_id=organization.id,
            name="Main location",
            timezone=data.timezone,
            phone=data.contact_phone,
        )
    )
    await db.commit()
    await db.refresh(organization)
    return organization


async def list_user_organizations(
    db: AsyncSession, user: User
) -> list[tuple[Organization, MembershipRole, uuid.UUID | None]]:
    result = await db.execute(
        select(Organization, OrganizationMembership.role, StaffProfile.id)
        .join(OrganizationMembership, OrganizationMembership.organization_id == Organization.id)
        .outerjoin(StaffProfile, StaffProfile.membership_id == OrganizationMembership.id)
        .where(OrganizationMembership.user_id == user.id, OrganizationMembership.is_active.is_(True))
    )
    return [(row[0], row[1], row[2]) for row in result.all()]


async def get_organization_or_404(db: AsyncSession, organization_id: uuid.UUID) -> Organization:
    organization = await db.get(Organization, organization_id)
    if organization is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Organization not found")
    return organization


async def update_organization(
    db: AsyncSession, organization_id: uuid.UUID, data: OrganizationUpdate
) -> Organization:
    organization = await get_organization_or_404(db, organization_id)
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(organization, field, value)
    await db.commit()
    await db.refresh(organization)
    return organization


async def deactivate_organization(db: AsyncSession, organization_id: uuid.UUID) -> None:
    organization = await get_organization_or_404(db, organization_id)
    organization.is_active = False
    await db.commit()


async def get_or_create_client_membership(
    db: AsyncSession, organization_id: uuid.UUID, user: User
) -> OrganizationMembership:
    # Anyone can be a customer of any business without an explicit invite —
    # only staff/admin/owner roles are assigned deliberately. This lets a
    # brand-new user check availability or book immediately.
    result = await db.execute(
        select(OrganizationMembership).where(
            OrganizationMembership.organization_id == organization_id,
            OrganizationMembership.user_id == user.id,
        )
    )
    membership = result.scalar_one_or_none()
    if membership is not None:
        return membership

    membership = OrganizationMembership(user_id=user.id, organization_id=organization_id, role=MembershipRole.CLIENT)
    db.add(membership)
    await db.commit()
    await db.refresh(membership)
    return membership
