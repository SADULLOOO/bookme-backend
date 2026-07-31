from pydantic import BaseModel, Field

from app.schemas.booking import BookingOut


class ChatMessage(BaseModel):
    role: str = Field(pattern=r"^(user|assistant)$")
    content: str


class AiChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    history: list[ChatMessage] = Field(default_factory=list, max_length=40)


class AiChatResponse(BaseModel):
    reply: str
    booking: BookingOut | None = None
