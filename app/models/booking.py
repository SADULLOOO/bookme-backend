import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, Enum, ForeignKey, Integer, Numeric, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.enums import BookingStatus, DepositStatus
from app.models.mixins import TimestampMixin, UUIDPKMixin


class Booking(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "bookings"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE")
    )
    branch_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("branches.id", ondelete="CASCADE"))
    service_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("services.id", ondelete="RESTRICT"))
    staff_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("staff_profiles.id", ondelete="RESTRICT")
    )
    client_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"))
    # Groups occurrences created together by the recurring-booking endpoint.
    # Not a FK to another table — there's no separate series metadata, each
    # occurrence is a fully independent Booking that just shares this tag.
    series_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), nullable=True, index=True)

    start_time: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    end_time: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Snapshotted from the Service at booking time, so a later change to the
    # service's buffer settings never retroactively alters past bookings.
    buffer_before_minutes: Mapped[int] = mapped_column(Integer, default=0)
    buffer_after_minutes: Mapped[int] = mapped_column(Integer, default=0)
    # start_time/end_time widened by the buffers above, computed in Python at
    # booking time. Postgres won't allow a GENERATED column to do this itself
    # (timestamptz +/- interval is only STABLE, not IMMUTABLE), so these are
    # plain stored columns that the DB-level anti-double-booking EXCLUDE
    # constraint (see migration) indexes directly via tstzrange(...).
    blocked_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    blocked_end: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[BookingStatus] = mapped_column(Enum(BookingStatus, name="booking_status"), default=BookingStatus.PENDING)
    notes: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    cancellation_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    deposit_amount: Mapped[Optional[float]] = mapped_column(Numeric(10, 2), nullable=True)
    deposit_currency: Mapped[Optional[str]] = mapped_column(String(3), nullable=True)
    deposit_status: Mapped[DepositStatus] = mapped_column(
        Enum(DepositStatus, name="deposit_status"), default=DepositStatus.NOT_REQUIRED
    )
    stripe_payment_intent_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    branch: Mapped["Branch"] = relationship(back_populates="bookings")
    service: Mapped["Service"] = relationship(back_populates="bookings")
    staff: Mapped["StaffProfile"] = relationship(back_populates="bookings")
    client: Mapped["User"] = relationship(back_populates="bookings")
