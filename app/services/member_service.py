import uuid

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import MembershipRole
from app.models.membership import OrganizationMembership
from app.models.user import User

PRIVILEGED_ROLES = (MembershipRole.OWNER, MembershipRole.ADMIN)


async def list_members(db: AsyncSession, organization_id: uuid.UUID) -> list[tuple[OrganizationMembership, User]]:
    result = await db.execute(
        select(OrganizationMembership, User)
        .join(User, OrganizationMembership.user_id == User.id)
        .where(OrganizationMembership.organization_id == organization_id)
        .order_by(OrganizationMembership.created_at)
    )
    return [(row[0], row[1]) for row in result.all()]


async def get_member_or_404(
    db: AsyncSession, organization_id: uuid.UUID, membership_id: uuid.UUID
) -> tuple[OrganizationMembership, User]:
    result = await db.execute(
        select(OrganizationMembership, User)
        .join(User, OrganizationMembership.user_id == User.id)
        .where(OrganizationMembership.id == membership_id, OrganizationMembership.organization_id == organization_id)
    )
    row = result.first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Member not found")
    return row[0], row[1]


async def _count_owners(db: AsyncSession, organization_id: uuid.UUID) -> int:
    result = await db.execute(
        select(func.count()).where(
            OrganizationMembership.organization_id == organization_id,
            OrganizationMembership.role == MembershipRole.OWNER,
            OrganizationMembership.is_active.is_(True),
        )
    )
    return result.scalar_one()


async def update_member_role(
    db: AsyncSession,
    organization_id: uuid.UUID,
    membership_id: uuid.UUID,
    new_role: MembershipRole,
    actor: OrganizationMembership,
) -> tuple[OrganizationMembership, User]:
    membership, user = await get_member_or_404(db, organization_id, membership_id)

    touches_privileged = membership.role in PRIVILEGED_ROLES or new_role in PRIVILEGED_ROLES
    if actor.role != MembershipRole.OWNER and touches_privileged:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Only an owner can grant or modify owner/admin access"
        )

    if membership.role == MembershipRole.OWNER and new_role != MembershipRole.OWNER:
        if await _count_owners(db, organization_id) <= 1:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail="Organization must have at least one owner"
            )

    membership.role = new_role
    await db.commit()
    await db.refresh(membership)
    return membership, user


async def remove_member(
    db: AsyncSession, organization_id: uuid.UUID, membership_id: uuid.UUID, actor: OrganizationMembership
) -> None:
    membership, _ = await get_member_or_404(db, organization_id, membership_id)

    if actor.role != MembershipRole.OWNER and membership.role in PRIVILEGED_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Only an owner can remove an owner/admin member"
        )

    if membership.role == MembershipRole.OWNER and await _count_owners(db, organization_id) <= 1:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot remove the only owner")

    await db.delete(membership)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot remove this member — they have existing booking history",
        )
