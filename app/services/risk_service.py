import uuid
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.booking import Booking
from app.models.enums import BookingStatus

MIN_SAMPLE_SIZE = 3
HIGH_RISK_THRESHOLD = 0.4
MEDIUM_RISK_THRESHOLD = 0.15


@dataclass
class NoShowRisk:
    score: float
    label: str
    total_past_bookings: int
    no_show_count: int
    cancelled_count: int

    @property
    def is_high(self) -> bool:
        return self.label == "high"


async def get_client_no_show_risk(
    db: AsyncSession, organization_id: uuid.UUID, client_id: uuid.UUID
) -> NoShowRisk:
    """Heuristic risk score from the client's own history at this organization:
    a mix of past no-shows (full weight) and late cancellations (half weight)
    over their completed-or-worse booking count. Needs a minimum sample size
    before it says anything more specific than 'unknown' — a brand-new client
    isn't risky, they're just unknown."""
    result = await db.execute(
        select(Booking.status, func.count())
        .where(
            Booking.organization_id == organization_id,
            Booking.client_id == client_id,
            Booking.status.in_([BookingStatus.COMPLETED, BookingStatus.NO_SHOW, BookingStatus.CANCELLED]),
        )
        .group_by(Booking.status)
    )
    counts = dict(result.all())
    no_show = counts.get(BookingStatus.NO_SHOW, 0)
    cancelled = counts.get(BookingStatus.CANCELLED, 0)
    completed = counts.get(BookingStatus.COMPLETED, 0)
    total = no_show + cancelled + completed

    if total < MIN_SAMPLE_SIZE:
        return NoShowRisk(score=0.0, label="unknown", total_past_bookings=total, no_show_count=no_show, cancelled_count=cancelled)

    score = min(1.0, (no_show + 0.5 * cancelled) / total)

    if score >= HIGH_RISK_THRESHOLD:
        label = "high"
    elif score >= MEDIUM_RISK_THRESHOLD:
        label = "medium"
    else:
        label = "low"

    return NoShowRisk(
        score=round(score, 2), label=label, total_past_bookings=total, no_show_count=no_show, cancelled_count=cancelled
    )
