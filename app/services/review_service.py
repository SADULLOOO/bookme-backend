import uuid
from typing import Sequence

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.booking import Booking
from app.models.enums import BookingStatus, NotificationKind
from app.models.membership import OrganizationMembership
from app.models.organization import Organization
from app.models.review import Review
from app.models.service import Service
from app.models.staff import StaffProfile
from app.models.user import User
from app.schemas.review import RatingSummary, ReviewCreate, ReviewListOut, ReviewOut
from app.services import notification_hub


def _display_name(full_name: str) -> str:
    parts = full_name.strip().split()
    if len(parts) <= 1:
        return full_name.strip()
    return f"{parts[0]} {parts[-1][0]}."


def _to_review_out(review: Review, client: User) -> ReviewOut:
    return ReviewOut(
        id=review.id,
        booking_id=review.booking_id,
        organization_id=review.organization_id,
        staff_id=review.staff_id,
        service_id=review.service_id,
        rating=review.rating,
        comment=review.comment,
        client_display_name=_display_name(client.full_name),
        created_at=review.created_at,
    )


async def create_review(db: AsyncSession, client: User, data: ReviewCreate) -> ReviewOut:
    booking = await db.get(Booking, data.booking_id)
    if booking is None or booking.client_id != client.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking not found")
    if booking.status != BookingStatus.COMPLETED:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Only completed bookings can be reviewed"
        )

    existing = await db.execute(select(Review.id).where(Review.booking_id == booking.id))
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This booking has already been reviewed")

    review = Review(
        booking_id=booking.id,
        organization_id=booking.organization_id,
        staff_id=booking.staff_id,
        service_id=booking.service_id,
        client_id=client.id,
        rating=data.rating,
        comment=data.comment,
    )
    db.add(review)
    await db.commit()
    await db.refresh(review)

    result = await db.execute(
        select(User.id)
        .join(OrganizationMembership, OrganizationMembership.user_id == User.id)
        .join(StaffProfile, StaffProfile.membership_id == OrganizationMembership.id)
        .where(StaffProfile.id == booking.staff_id)
    )
    staff_user_id = result.scalar_one_or_none()
    if staff_user_id is not None:
        service = await db.get(Service, booking.service_id)
        stars = "★" * data.rating + "☆" * (5 - data.rating)
        await notification_hub.push(
            db,
            staff_user_id,
            NotificationKind.REVIEW_RECEIVED,
            "New review",
            f"{stars} for {service.name if service else 'your service'}",
            link="/app/dashboard",
            title_key="notif.reviewReceived.title",
            body_key="notif.reviewReceived.body",
            params={"stars": stars, "service": service.name if service else ""},
        )

    return _to_review_out(review, client)


async def _rating_summary(db: AsyncSession, *clauses) -> RatingSummary:
    stmt = select(func.avg(Review.rating), func.count(Review.id)).where(*clauses)
    result = await db.execute(stmt)
    avg, count = result.one()
    return RatingSummary(average_rating=float(avg) if avg is not None else None, review_count=count)


async def _list_reviews(db: AsyncSession, *clauses) -> list[ReviewOut]:
    stmt = (
        select(Review, User)
        .join(User, Review.client_id == User.id)
        .where(*clauses)
        .order_by(Review.created_at.desc())
    )
    result = await db.execute(stmt)
    return [_to_review_out(review, user) for review, user in result.all()]


async def list_reviews_for_staff(db: AsyncSession, staff_id: uuid.UUID) -> ReviewListOut:
    summary = await _rating_summary(db, Review.staff_id == staff_id)
    reviews = await _list_reviews(db, Review.staff_id == staff_id)
    return ReviewListOut(summary=summary, reviews=reviews)


async def list_reviews_for_organization(db: AsyncSession, organization_id: uuid.UUID) -> ReviewListOut:
    summary = await _rating_summary(db, Review.organization_id == organization_id)
    reviews = await _list_reviews(db, Review.organization_id == organization_id)
    return ReviewListOut(summary=summary, reviews=reviews)


async def get_staff_rating_summaries(
    db: AsyncSession, staff_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, tuple[float | None, int]]:
    if not staff_ids:
        return {}
    stmt = (
        select(Review.staff_id, func.avg(Review.rating), func.count(Review.id))
        .where(Review.staff_id.in_(staff_ids))
        .group_by(Review.staff_id)
    )
    result = await db.execute(stmt)
    return {row[0]: (float(row[1]) if row[1] is not None else None, row[2]) for row in result.all()}


async def get_org_rating_summaries(
    db: AsyncSession, organization_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, tuple[float | None, int]]:
    if not organization_ids:
        return {}
    stmt = (
        select(Review.organization_id, func.avg(Review.rating), func.count(Review.id))
        .where(Review.organization_id.in_(organization_ids))
        .group_by(Review.organization_id)
    )
    result = await db.execute(stmt)
    return {row[0]: (float(row[1]) if row[1] is not None else None, row[2]) for row in result.all()}


async def get_top_organizations(
    db: AsyncSession, *, business_type: str | None = None, limit: int = 5
) -> list[dict]:
    """Ranks active businesses by average rating (ties broken by review
    count) — "most reviewed and highest rated" is what both the platform
    stats dashboard and the AI assistant's "which clinic is best" tool mean
    by "best"."""
    stmt = (
        select(
            Organization.id,
            Organization.name,
            Organization.slug,
            Organization.business_type,
            func.avg(Review.rating).label("avg_rating"),
            func.count(Review.id).label("review_count"),
        )
        .join(Review, Review.organization_id == Organization.id)
        .where(Organization.is_active.is_(True))
    )
    if business_type:
        stmt = stmt.where(Organization.business_type == business_type)
    stmt = stmt.group_by(Organization.id).order_by(func.avg(Review.rating).desc(), func.count(Review.id).desc()).limit(limit)
    result = await db.execute(stmt)
    return [
        {
            "id": row.id,
            "name": row.name,
            "slug": row.slug,
            "business_type": row.business_type,
            "average_rating": float(row.avg_rating),
            "review_count": row.review_count,
        }
        for row in result.all()
    ]
