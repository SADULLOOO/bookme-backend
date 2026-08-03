import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import JSON, DateTime, Enum, ForeignKey, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.enums import NotificationKind
from app.models.mixins import TimestampMixin, UUIDPKMixin


class UserNotification(UUIDPKMixin, TimestampMixin, Base):
    """A single entry in a user's notification bell. `title`/`body` are a
    pre-rendered English fallback (useful for admin inspection); the frontend
    prefers `title_key`/`body_key` + `params` when present so the bell renders
    in whatever language the viewer has selected, not whatever language was
    active on the server when the event happened."""

    __tablename__ = "user_notifications"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[NotificationKind] = mapped_column(Enum(NotificationKind, name="notification_kind"))
    title: Mapped[str] = mapped_column(String(255))
    body: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    # i18n keys (see frontend src/lib/i18n/translations.ts) + the values to
    # interpolate into them — null title_key means only the English fallback
    # above is available (e.g. rows written before this column existed).
    title_key: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    body_key: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    params: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    # Client-side route to open when tapped, e.g. "/app/bookings" or "/app/chat".
    link: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    read_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    user: Mapped["User"] = relationship()
