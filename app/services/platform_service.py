import uuid
from datetime import datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import MembershipRole
from app.models.membership import OrganizationMembership
from app.models.organization import Organization
from app.models.review import Review
from app.models.user import User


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

    top_rows = (
        await db.execute(
            select(
                Organization.name,
                Organization.slug,
                Organization.business_type,
                func.avg(Review.rating).label("avg_rating"),
                func.count(Review.id).label("review_count"),
            )
            .join(Review, Review.organization_id == Organization.id)
            .where(Organization.is_active.is_(True))
            .group_by(Organization.id)
            .order_by(func.avg(Review.rating).desc(), func.count(Review.id).desc())
            .limit(5)
        )
    ).all()
    top_businesses = [
        {
            "name": row.name,
            "slug": row.slug,
            "business_type": row.business_type,
            "average_rating": float(row.avg_rating),
            "review_count": row.review_count,
        }
        for row in top_rows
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
