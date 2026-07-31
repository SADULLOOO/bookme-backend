import uuid

from pydantic import BaseModel


class PublicStaffOut(BaseModel):
    id: uuid.UUID
    branch_id: uuid.UUID
    title: str | None
    bio: str | None
    avatar_url: str | None
    calendar_color: str | None
    full_name: str
