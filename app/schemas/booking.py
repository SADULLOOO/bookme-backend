import enum
import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import BookingStatus, DepositStatus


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
    series_id: uuid.UUID | None
    start_time: datetime
    end_time: datetime
    status: BookingStatus
    notes: str | None
    cancellation_reason: str | None
    cancelled_at: datetime | None
    deposit_amount: Decimal | None
    deposit_currency: str | None
    deposit_status: DepositStatus
    created_at: datetime
    payment_client_secret: str | None = None


class RecurrenceFrequency(str, enum.Enum):
    WEEKLY = "weekly"
    BIWEEKLY = "biweekly"
    MONTHLY = "monthly"


class RecurringBookingCreate(BaseModel):
    branch_id: uuid.UUID
    service_id: uuid.UUID
    staff_id: uuid.UUID
    start_time: datetime
    frequency: RecurrenceFrequency
    occurrences: int = Field(ge=2, le=52)
    notes: str | None = Field(default=None, max_length=2000)


class FailedOccurrence(BaseModel):
    start_time: datetime
    reason: str


class RecurringBookingResult(BaseModel):
    series_id: uuid.UUID
    created: list[BookingOut]
    failed: list[FailedOccurrence]
