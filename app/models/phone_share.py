import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, Enum, ForeignKey
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.enums import PhoneShareStatus
from app.models.mixins import TimestampMixin, UUIDPKMixin


class PhoneShareRequest(UUIDPKMixin, TimestampMixin, Base):
    """A staff member's request to see a client's phone number, and the
    client's yes/no answer to it. Scoped to one (staff, client) pair per
    organization — approving once covers every future booking with that
    staff member, not just the booking that prompted the request."""

    __tablename__ = "phone_share_requests"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE")
    )
    staff_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("staff_profiles.id", ondelete="CASCADE")
    )
    client_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"))
    booking_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("bookings.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[PhoneShareStatus] = mapped_column(
        Enum(PhoneShareStatus, name="phone_share_status"), default=PhoneShareStatus.PENDING
    )
    responded_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    organization: Mapped["Organization"] = relationship()
    staff: Mapped["StaffProfile"] = relationship()
    client: Mapped["User"] = relationship()
    booking: Mapped[Optional["Booking"]] = relationship()
