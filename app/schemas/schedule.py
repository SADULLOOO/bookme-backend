import uuid
from datetime import date, time

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.enums import ScheduleExceptionType


class WorkingHoursCreate(BaseModel):
    day_of_week: int = Field(ge=0, le=6)
    start_time: time
    end_time: time

    @field_validator("end_time")
    @classmethod
    def end_after_start(cls, v, info):
        start = info.data.get("start_time")
        if start is not None and v <= start:
            raise ValueError("end_time must be after start_time")
        return v


class WorkingHoursUpdate(BaseModel):
    day_of_week: int | None = Field(default=None, ge=0, le=6)
    start_time: time | None = None
    end_time: time | None = None
    is_active: bool | None = None


class WorkingHoursOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    staff_id: uuid.UUID
    day_of_week: int
    start_time: time
    end_time: time
    is_active: bool


class ScheduleExceptionCreate(BaseModel):
    date: date
    start_time: time | None = None
    end_time: time | None = None
    type: ScheduleExceptionType
    reason: str | None = Field(default=None, max_length=500)


class ScheduleExceptionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    staff_id: uuid.UUID | None
    date: date
    start_time: time | None
    end_time: time | None
    type: ScheduleExceptionType
    reason: str | None
