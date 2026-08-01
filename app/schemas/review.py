import uuid
from datetime import datetime
from typing import List

from pydantic import BaseModel, ConfigDict, Field


class ReviewCreate(BaseModel):
    booking_id: uuid.UUID
    rating: int = Field(ge=1, le=5)
    comment: str | None = Field(default=None, max_length=1000)


class ReviewOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    booking_id: uuid.UUID
    organization_id: uuid.UUID
    staff_id: uuid.UUID
    service_id: uuid.UUID
    rating: int
    comment: str | None
    # First name + last initial only — a reviewer's full name isn't shown publicly.
    client_display_name: str
    created_at: datetime


class RatingSummary(BaseModel):
    average_rating: float | None
    review_count: int


class ReviewListOut(BaseModel):
    summary: RatingSummary
    reviews: List[ReviewOut]
