import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.models.enums import PhoneShareStatus


class PhoneShareRequestCreate(BaseModel):
    booking_id: uuid.UUID | None = None


class PhoneShareRespond(BaseModel):
    approve: bool


class PhoneShareRequestOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    staff_id: uuid.UUID
    client_id: uuid.UUID
    booking_id: uuid.UUID | None
    status: PhoneShareStatus
    responded_at: datetime | None
    created_at: datetime


class ClientPhoneOut(BaseModel):
    client_id: uuid.UUID
    phone: str | None
