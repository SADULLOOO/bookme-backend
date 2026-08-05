import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class AiChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)


class AiMessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    role: str
    content: str
    created_at: datetime


class AiChatResponse(BaseModel):
    reply: AiMessageOut
