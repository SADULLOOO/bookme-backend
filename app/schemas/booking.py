import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import BookingStatus


class BookingCreate(BaseModel):
    branch_id: uuid.UUID
    service_id: uuid.UUID
    staff_id: uuid.UUID
    start_time: datetime
    notes: str | None = Field(default=None, max_length=2000)


class BookingCancel(BaseModel):
    reason: str | None = Field(default=None, max_length=500)


class BookingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    branch_id: uuid.UUID
    service_id: uuid.UUID
    staff_id: uuid.UUID
    client_id: uuid.UUID
    start_time: datetime
    end_time: datetime
    status: BookingStatus
    notes: str | None
    cancellation_reason: str | None
    cancelled_at: datetime | None
    created_at: datetime
