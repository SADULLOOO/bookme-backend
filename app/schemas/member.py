import uuid
from datetime import datetime

from pydantic import BaseModel, EmailStr

from app.models.enums import MembershipRole


class MemberRoleUpdate(BaseModel):
    role: MembershipRole


class MemberOut(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    role: MembershipRole
    is_active: bool
    full_name: str
    email: EmailStr
    joined_at: datetime
