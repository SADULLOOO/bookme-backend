import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.models.enums import MembershipRole


class OrganizationCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    slug: str | None = Field(default=None, min_length=1, max_length=255, pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")
    business_type: str = Field(min_length=1, max_length=100)
    timezone: str = Field(default="UTC", max_length=64)
    contact_email: EmailStr
    contact_phone: str | None = Field(default=None, max_length=32)


class OrganizationUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    business_type: str | None = Field(default=None, min_length=1, max_length=100)
    timezone: str | None = Field(default=None, max_length=64)
    contact_email: EmailStr | None = None
    contact_phone: str | None = Field(default=None, max_length=32)


class OrganizationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    slug: str
    business_type: str
    timezone: str
    contact_email: str
    contact_phone: str | None
    is_active: bool
    created_at: datetime


class OrganizationWithRoleOut(OrganizationOut):
    # Role isn't in the JWT (it's org-scoped, see get_membership), so the
    # frontend needs it surfaced here to know what a signed-in user can do
    # in each of their organizations without an owner/admin-only members call.
    role: MembershipRole
    # Set only when this user's membership has a staff profile in this org —
    # lets the frontend scope a staff member's own dashboard (their bookings,
    # their reviews) without a separate lookup.
    staff_id: uuid.UUID | None = None
