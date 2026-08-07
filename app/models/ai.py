import uuid

from sqlalchemy import ForeignKey, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.mixins import TimestampMixin, UUIDPKMixin


class AiMessage(UUIDPKMixin, TimestampMixin, Base):
    """One persistent thread per user with the AI assistant — history is
    never cleared, only paginated. Only user/assistant turns are stored;
    the tool-call round-trips within a single reply aren't persisted."""

    __tablename__ = "ai_messages"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    role: Mapped[str] = mapped_column(String(16))
    content: Mapped[str] = mapped_column(String(4000))

    user: Mapped["User"] = relationship()


class AiSettings(UUIDPKMixin, TimestampMixin, Base):
    """Singleton row (always just the first one found — self-healing if it's
    ever missing) holding the platform-wide active AI provider. Deliberately
    not an env var: the platform admin needs to flip this live, from the UI,
    without a redeploy."""

    __tablename__ = "ai_settings"

    active_provider: Mapped[str] = mapped_column(String(16), default="groq", server_default="groq")
