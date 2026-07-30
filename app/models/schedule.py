import uuid
from datetime import date, time
from typing import Optional

from sqlalchemy import Boolean, Date, Enum, ForeignKey, Integer, String, Time
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.enums import ScheduleExceptionType
from app.models.mixins import TimestampMixin, UUIDPKMixin


class WorkingHours(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "working_hours"

    staff_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("staff_profiles.id", ondelete="CASCADE")
    )
    day_of_week: Mapped[int] = mapped_column(Integer)  # 0=Monday .. 6=Sunday
    start_time: Mapped[time] = mapped_column(Time)
    end_time: Mapped[time] = mapped_column(Time)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    staff: Mapped["StaffProfile"] = relationship(back_populates="working_hours")


class ScheduleException(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "schedule_exceptions"

    staff_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("staff_profiles.id", ondelete="CASCADE"), nullable=True
    )
    branch_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("branches.id", ondelete="CASCADE"), nullable=True
    )
    date: Mapped[date] = mapped_column(Date)
    start_time: Mapped[time | None] = mapped_column(Time, nullable=True)
    end_time: Mapped[time | None] = mapped_column(Time, nullable=True)
    type: Mapped[ScheduleExceptionType] = mapped_column(Enum(ScheduleExceptionType, name="schedule_exception_type"))
    reason: Mapped[str | None] = mapped_column(String(500), nullable=True)

    staff: Mapped[Optional["StaffProfile"]] = relationship(back_populates="schedule_exceptions")
