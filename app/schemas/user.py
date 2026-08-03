import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator

from app.schemas.application import BusinessApplicationCreate, StaffApplicationCreate


class UserCreate(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(min_length=1, max_length=255)
    # Required at registration so staff can request it from clients later
    # (see the phone-share consent flow) without hitting a null value.
    phone: str = Field(min_length=6, max_length=32, pattern=r"^\+?[0-9][0-9 ()-]{5,30}$")
    # At most one of these — set when the "who are you?" step on registration
    # picked "employee" or "business owner" instead of "client". Neither set
    # means a plain client account, same as before this existed.
    staff_application: StaffApplicationCreate | None = None
    business_application: BusinessApplicationCreate | None = None

    @model_validator(mode="after")
    def _at_most_one_application(self) -> "UserCreate":
        if self.staff_application is not None and self.business_application is not None:
            raise ValueError("Choose either a staff application or a business application, not both")
        return self


class UserUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=255)
    phone: str | None = Field(default=None, max_length=32)
    avatar_url: str | None = Field(default=None, max_length=500)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: EmailStr
    full_name: str
    phone: str | None
    avatar_url: str | None
    is_active: bool
    is_email_verified: bool
    is_platform_admin: bool
    created_at: datetime


class PlatformUserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: EmailStr
    full_name: str
    phone: str | None
    avatar_url: str | None
    is_active: bool
    is_email_verified: bool
    is_platform_admin: bool
    created_at: datetime
    deleted_at: datetime | None
