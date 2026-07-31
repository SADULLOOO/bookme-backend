import uuid
from collections import defaultdict
from datetime import date, datetime, time, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.booking import Booking
from app.models.branch import Branch
from app.models.enums import BookingStatus
from app.models.membership import OrganizationMembership
from app.models.service import Service
from app.models.staff import StaffProfile
from app.models.user import User


async def get_overview(db: AsyncSession, organization_id: uuid.UUID, from_date: date, to_date: date) -> dict:
    range_start = datetime.combine(from_date, time.min, tzinfo=timezone.utc)
    range_end = datetime.combine(to_date, time.max, tzinfo=timezone.utc)

    result = await db.execute(
        select(Booking).where(
            Booking.organization_id == organization_id,
            Booking.start_time >= range_start,
            Booking.start_time <= range_end,
        )
    )
    bookings = list(result.scalars().all())

    total = len(bookings)
    completed = [b for b in bookings if b.status == BookingStatus.COMPLETED]
    cancelled_count = sum(1 for b in bookings if b.status == BookingStatus.CANCELLED)
    no_show_count = sum(1 for b in bookings if b.status == BookingStatus.NO_SHOW)
    finished_total = len(completed) + cancelled_count + no_show_count
    no_show_rate = round(no_show_count / finished_total, 3) if finished_total else 0.0

    service_ids = {b.service_id for b in completed}
    services_by_id: dict[uuid.UUID, Service] = {}
    if service_ids:
        result = await db.execute(select(Service).where(Service.id.in_(service_ids)))
        services_by_id = {s.id: s for s in result.scalars().all()}

    revenue_by_currency: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
    for b in completed:
        service = services_by_id.get(b.service_id)
        if service:
            revenue_by_currency[service.currency] += service.price

    branch_ids = {b.branch_id for b in bookings}
    branches_by_id: dict[uuid.UUID, Branch] = {}
    if branch_ids:
        result = await db.execute(select(Branch).where(Branch.id.in_(branch_ids)))
        branches_by_id = {br.id: br for br in result.scalars().all()}

    hour_counts: dict[int, int] = defaultdict(int)
    for b in bookings:
        branch = branches_by_id.get(b.branch_id)
        tz = ZoneInfo(branch.timezone) if branch else timezone.utc
        hour_counts[b.start_time.astimezone(tz).hour] += 1

    staff_ids = {b.staff_id for b in bookings}
    staff_stats: dict[uuid.UUID, dict] = {sid: {"count": 0, "minutes": 0} for sid in staff_ids}
    for b in bookings:
        stats = staff_stats[b.staff_id]
        stats["count"] += 1
        stats["minutes"] += int((b.end_time - b.start_time).total_seconds() // 60)

    staff_names: dict[uuid.UUID, str] = {}
    if staff_ids:
        result = await db.execute(
            select(StaffProfile.id, User.full_name)
            .join(OrganizationMembership, StaffProfile.membership_id == OrganizationMembership.id)
            .join(User, OrganizationMembership.user_id == User.id)
            .where(StaffProfile.id.in_(staff_ids))
        )
        staff_names = dict(result.all())

    return {
        "total_bookings": total,
        "completed_count": len(completed),
        "cancelled_count": cancelled_count,
        "no_show_count": no_show_count,
        "no_show_rate": no_show_rate,
        "revenue": [{"currency": c, "amount": amt} for c, amt in revenue_by_currency.items()],
        "busiest_hours": [{"hour": h, "count": c} for h, c in sorted(hour_counts.items())],
        "staff_utilization": [
            {
                "staff_id": sid,
                "staff_name": staff_names.get(sid, "Unknown"),
                "booking_count": s["count"],
                "total_minutes": s["minutes"],
            }
            for sid, s in staff_stats.items()
        ],
    }
