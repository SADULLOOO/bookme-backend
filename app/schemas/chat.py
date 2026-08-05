import uuid
from datetime import datetime
from typing import List

from pydantic import BaseModel, Field

from app.models.enums import MembershipRole


class ChatConversationCreate(BaseModel):
    organization_id: uuid.UUID


class ChatMessageCreate(BaseModel):
    body: str = Field(min_length=1, max_length=4000)


class ChatMessageOut(BaseModel):
    id: uuid.UUID
    conversation_id: uuid.UUID
    sender_id: uuid.UUID
    sender_role: MembershipRole
    sender_name: str
    body: str
    created_at: datetime
    read_at: datetime | None


class ChatConversationOut(BaseModel):
    id: uuid.UUID
    # None for a platform-support thread — it isn't tied to any business.
    organization_id: uuid.UUID | None
    organization_name: str
    client_id: uuid.UUID
    client_name: str
    last_message_at: datetime | None
    last_message_preview: str | None
    unread_count: int


class ChatMessageListOut(BaseModel):
    conversation: ChatConversationOut
    messages: List[ChatMessageOut]
