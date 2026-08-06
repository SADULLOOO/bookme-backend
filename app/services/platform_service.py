import uuid
from datetime import datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import MembershipRole
from app.models.membership import OrganizationMembership
from app.models.organization import Organization
from app.models.user import User
from app.services import review_service


async def list_users(db: AsyncSession, *, include_deleted: bool, q: str | None) -> list[User]:
    stmt = select(User)
    if not include_deleted:
        stmt = stmt.where(User.deleted_at.is_(None))
    if q:
        stmt = stmt.where((User.full_name.ilike(f"%{q}%")) | (User.email.ilike(f"%{q}%")))
    stmt = stmt.order_by(User.created_at.desc())
    result = await db.execute(stmt)
    return list(result.scalars().all())


async def list_trashed_users(db: AsyncSession) -> list[User]:
    result = await db.execute(
        select(User).where(User.deleted_at.is_not(None)).order_by(User.deleted_at.desc())
    )
    return list(result.scalars().all())


async def get_user_or_404(db: AsyncSession, user_id: uuid.UUID) -> User:
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    return user


async def soft_delete_user(db: AsyncSession, actor: User, user_id: uuid.UUID) -> User:
    user = await get_user_or_404(db, user_id)
    if user.id == actor.id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="You can't remove your own account here")
    if user.is_platform_admin:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Can't remove another platform admin")

    user.deleted_at = datetime.now(timezone.utc)
    # Revoke every outstanding session immediately, same mechanism as logout.
    user.token_version += 1
    await db.commit()
    await db.refresh(user)
    return user


async def restore_user(db: AsyncSession, user_id: uuid.UUID) -> User:
    user = await get_user_or_404(db, user_id)
    user.deleted_at = None
    await db.commit()
    await db.refresh(user)
    return user


async def permanently_delete_user(db: AsyncSession, actor: User, user_id: uuid.UUID) -> None:
    """Only reachable on an already soft-deleted user — see the router.
    Hard-removes the row; every other table cascades except bookings.client_id
    (ON DELETE RESTRICT), which blocks this if the user has real booking
    history, same tradeoff as permanently_delete_member."""
    user = await get_user_or_404(db, user_id)
    if user.id == actor.id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="You can't delete your own account here")
    if user.deleted_at is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Deactivate this user first before deleting permanently"
        )
    # Core-level DELETE, not db.delete(user) — same ORM unit-of-work gotcha as
    # permanently_delete_member: it doesn't trust the DB's own ON DELETE
    # CASCADE/RESTRICT and tries to resolve every dependent row itself first.
    try:
        await db.execute(delete(User).where(User.id == user_id))
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot permanently delete this user — they have existing booking history",
        )


async def get_platform_stats(db: AsyncSession) -> dict:
    total_users = (await db.execute(select(func.count()).select_from(User).where(User.deleted_at.is_(None)))).scalar_one()
    total_businesses = (
        await db.execute(select(func.count()).select_from(Organization).where(Organization.is_active.is_(True)))
    ).scalar_one()

    by_type_rows = (
        await db.execute(
            select(Organization.business_type, func.count())
            .where(Organization.is_active.is_(True))
            .group_by(Organization.business_type)
        )
    ).all()
    by_business_type = {row[0]: row[1] for row in by_type_rows}

    # Truncate in UTC explicitly — the DB session's local timezone (e.g.
    # Asia/Tashkent, UTC+5) otherwise shifts the month boundary, and a plain
    # date_trunc('month', created_at) can silently land one calendar month
    # off from what strftime("%Y-%m") reports once read back as UTC.
    user_month = func.date_trunc("month", func.timezone("UTC", User.created_at)).label("month")
    signups_rows = (
        await db.execute(
            select(user_month, func.count())
            .where(User.deleted_at.is_(None))
            .group_by(user_month)
            .order_by(user_month)
        )
    ).all()
    user_growth = [{"month": row[0].strftime("%Y-%m"), "count": row[1]} for row in signups_rows]

    org_month = func.date_trunc("month", func.timezone("UTC", Organization.created_at)).label("month")
    businesses_rows = (
        await db.execute(
            select(org_month, func.count())
            .where(Organization.is_active.is_(True))
            .group_by(org_month)
            .order_by(org_month)
        )
    ).all()
    business_growth = [{"month": row[0].strftime("%Y-%m"), "count": row[1]} for row in businesses_rows]

    total_owners = (
        await db.execute(
            select(func.count(func.distinct(OrganizationMembership.user_id))).where(
                OrganizationMembership.role == MembershipRole.OWNER, OrganizationMembership.is_active.is_(True)
            )
        )
    ).scalar_one()

    top_orgs = await review_service.get_top_organizations(db, limit=5)
    top_businesses = [
        {
            "name": org["name"],
            "slug": org["slug"],
            "business_type": org["business_type"],
            "average_rating": org["average_rating"],
            "review_count": org["review_count"],
        }
        for org in top_orgs
    ]

    return {
        "total_users": total_users,
        "total_businesses": total_businesses,
        "total_owners": total_owners,
        "by_business_type": by_business_type,
        "user_growth": user_growth,
        "business_growth": business_growth,
        "top_businesses": top_businesses,
    }
