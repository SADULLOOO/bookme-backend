import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class StaffCreate(BaseModel):
    email: EmailStr
    branch_id: uuid.UUID
    title: str | None = Field(default=None, max_length=255)
    bio: str | None = Field(default=None, max_length=2000)
    avatar_url: str | None = Field(default=None, max_length=500)
    calendar_color: str | None = Field(default=None, max_length=16)


class StaffUpdate(BaseModel):
    branch_id: uuid.UUID | None = None
    title: str | None = Field(default=None, max_length=255)
    bio: str | None = Field(default=None, max_length=2000)
    avatar_url: str | None = Field(default=None, max_length=500)
    calendar_color: str | None = Field(default=None, max_length=16)


class StaffOut(BaseModel):
    id: uuid.UUID
    membership_id: uuid.UUID
    branch_id: uuid.UUID
    title: str | None
    bio: str | None
    avatar_url: str | None
    calendar_color: str | None
    created_at: datetime
    full_name: str
    email: EmailStr


class StaffServiceAssign(BaseModel):
    price_override: Decimal | None = Field(default=None, ge=0)
    duration_override_minutes: int | None = Field(default=None, gt=0, le=1440)


class StaffServiceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    staff_id: uuid.UUID
    service_id: uuid.UUID
    price_override: Decimal | None
    duration_override_minutes: int | None
