from datetime import date, datetime
from typing import List, Optional

from sqlalchemy import Boolean, Date, DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.mixins import TimestampMixin, UUIDPKMixin


class User(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "users"

    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    full_name: Mapped[str] = mapped_column(String(255))
    avatar_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # Set while an email change is awaiting OTP confirmation; the live `email`
    # column only flips over once the new address is verified.
    pending_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Bumped on logout to invalidate every refresh token issued before that
    # point (embedded as the `ver` claim) — there's no server-side token
    # store, so this is what makes logout actually revoke sessions.
    token_version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_email_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    is_platform_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    # Soft delete: platform admins can remove a user from the platform without
    # destroying their history (bookings, reviews, memberships all still
    # reference them). A trashed user can no longer authenticate.
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Anti-abuse counter for the AI assistant's daily message limit — same
    # reset-on-date-change pattern as StaffProfile.schedule_edit_count.
    ai_message_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    ai_message_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)

    memberships: Mapped[List["OrganizationMembership"]] = relationship(back_populates="user")
    bookings: Mapped[List["Booking"]] = relationship(back_populates="client")
    reviews: Mapped[List["Review"]] = relationship(back_populates="client")
