import uuid
from typing import List

from sqlalchemy import ForeignKey, Integer, Numeric, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.mixins import TimestampMixin, UUIDPKMixin


class StaffProfile(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "staff_profiles"

    membership_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organization_memberships.id", ondelete="CASCADE"), unique=True
    )
    branch_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("branches.id", ondelete="CASCADE"))
    title: Mapped[str | None] = mapped_column(String(255), nullable=True)
    bio: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    avatar_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    calendar_color: Mapped[str | None] = mapped_column(String(16), nullable=True)

    membership: Mapped["OrganizationMembership"] = relationship(back_populates="staff_profile")
    branch: Mapped["Branch"] = relationship(back_populates="staff_profiles")
    services: Mapped[List["Service"]] = relationship(secondary="staff_services", back_populates="staff")
    working_hours: Mapped[List["WorkingHours"]] = relationship(back_populates="staff")
    schedule_exceptions: Mapped[List["ScheduleException"]] = relationship(back_populates="staff")
    bookings: Mapped[List["Booking"]] = relationship(back_populates="staff")


class StaffService(Base):
    __tablename__ = "staff_services"

    staff_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("staff_profiles.id", ondelete="CASCADE"), primary_key=True
    )
    service_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("services.id", ondelete="CASCADE"), primary_key=True
    )
    price_override: Mapped[float | None] = mapped_column(Numeric(10, 2), nullable=True)
    duration_override_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
