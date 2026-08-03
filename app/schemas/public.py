import uuid
from decimal import Decimal

from pydantic import BaseModel


class PublicStaffServiceOut(BaseModel):
    id: uuid.UUID
    name: str
    duration_minutes: int
    price: Decimal
    deposit_amount: Decimal | None


class PublicStaffOut(BaseModel):
    id: uuid.UUID
    branch_id: uuid.UUID
    title: str | None
    bio: str | None
    avatar_url: str | None
    calendar_color: str | None
    full_name: str
    average_rating: float | None
    review_count: int
    services: list[PublicStaffServiceOut]


class PublicOrganizationSummary(BaseModel):
    id: uuid.UUID
    name: str
    slug: str
    business_type: str
    # Free-text address of the organization's oldest active branch, not a
    # structured city — that's all Branch currently stores.
    location: str | None
    average_rating: float | None
    review_count: int
