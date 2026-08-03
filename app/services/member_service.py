import uuid

from fastapi import HTTPException, status
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import MembershipRole, NotificationKind
from app.models.membership import OrganizationMembership
from app.models.organization import Organization
from app.models.user import User
from app.services import notification_hub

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

    organization = await db.get(Organization, organization_id)
    await notification_hub.push(
        db,
        user.id,
        NotificationKind.ROLE_CHANGED,
        "Your role changed",
        f"You're now {new_role.value} at {organization.name if organization else 'this business'}",
        link="/app/home",
        title_key="notif.roleChanged.title",
        body_key="notif.roleChanged.body",
        params={"role": new_role.value, "org": organization.name if organization else ""},
    )

    return membership, user


async def remove_member(
    db: AsyncSession, organization_id: uuid.UUID, membership_id: uuid.UUID, actor: OrganizationMembership
) -> None:
    """Soft-delete — the membership row (and any staff profile / booking
    history) stays, just deactivated. `is_active=False` already gates every
    access check in the app (get_membership, org listings, etc.), so this is
    enough to fully revoke them immediately. Use `permanently_delete_member`
    for the separate, harder "empty the trash" action."""
    membership, _ = await get_member_or_404(db, organization_id, membership_id)

    if actor.role != MembershipRole.OWNER and membership.role in PRIVILEGED_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Only an owner can remove an owner/admin member"
        )

    if membership.role == MembershipRole.OWNER and await _count_owners(db, organization_id) <= 1:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot remove the only owner")

    membership.is_active = False
    await db.commit()


async def restore_member(
    db: AsyncSession, organization_id: uuid.UUID, membership_id: uuid.UUID, actor: OrganizationMembership
) -> tuple[OrganizationMembership, User]:
    membership, user = await get_member_or_404(db, organization_id, membership_id)
    if actor.role != MembershipRole.OWNER and membership.role in PRIVILEGED_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Only an owner can restore an owner/admin member"
        )
    membership.is_active = True
    await db.commit()
    await db.refresh(membership)
    return membership, user


async def permanently_delete_member(
    db: AsyncSession, organization_id: uuid.UUID, membership_id: uuid.UUID
) -> None:
    """Owner-only, and only reachable on an already-soft-deleted member — see
    the router. Hard-removes the row; blocked by the DB if booking/review
    history still references them (ondelete=RESTRICT on those FKs)."""
    membership, _ = await get_member_or_404(db, organization_id, membership_id)
    if membership.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Remove this member first before deleting permanently"
        )
    # A Core-level DELETE, not db.delete(membership) — the ORM's unit-of-work
    # doesn't know about the DB's ON DELETE CASCADE on staff_profiles and
    # tries to null out its NOT NULL membership_id itself instead of letting
    # Postgres cascade the row away, which fails outright.
    try:
        await db.execute(delete(OrganizationMembership).where(OrganizationMembership.id == membership_id))
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot permanently delete this member — they have existing booking history",
        )
