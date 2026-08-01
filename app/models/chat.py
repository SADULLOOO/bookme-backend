import uuid
from datetime import datetime
from typing import List, Optional

from sqlalchemy import DateTime, Enum, ForeignKey, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.enums import MembershipRole
from app.models.mixins import TimestampMixin, UUIDPKMixin


class ChatConversation(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "chat_conversations"
    # One running thread per client per business — like a DM thread, not a
    # per-booking ticket. Mirrors how a client only ever has one CLIENT
    # membership per organization (see get_or_create_client_membership).
    __table_args__ = (UniqueConstraint("organization_id", "client_id", name="uq_conversation_org_client"),)

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE")
    )
    client_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"))
    last_message_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    organization: Mapped["Organization"] = relationship()
    client: Mapped["User"] = relationship()
    messages: Mapped[List["ChatMessage"]] = relationship(
        back_populates="conversation", order_by="ChatMessage.created_at"
    )


class ChatMessage(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "chat_messages"

    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("chat_conversations.id", ondelete="CASCADE"), index=True
    )
    sender_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"))
    # Snapshotted at send time (same reasoning as Booking's buffer columns) —
    # a later role change or member removal shouldn't rewrite chat history.
    sender_role: Mapped[MembershipRole] = mapped_column(Enum(MembershipRole, name="membership_role", create_type=False))
    body: Mapped[str] = mapped_column(String(4000))
    read_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    conversation: Mapped["ChatConversation"] = relationship(back_populates="messages")
    sender: Mapped["User"] = relationship()
