import uuid
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict

from app.models.enums import WaitlistStatus


class WaitlistCreate(BaseModel):
    branch_id: uuid.UUID
    service_id: uuid.UUID
    staff_id: uuid.UUID | None = None
    date: date


class WaitlistOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    branch_id: uuid.UUID
    service_id: uuid.UUID
    staff_id: uuid.UUID | None
    client_id: uuid.UUID
    date: date
    status: WaitlistStatus
    notified_at: datetime | None
    created_at: datetime
