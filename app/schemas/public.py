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
