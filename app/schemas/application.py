import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import ApplicationStatus


class StaffApplicationCreate(BaseModel):
    organization_id: uuid.UUID
    desired_title: str = Field(min_length=1, max_length=255)
    cv_url: str = Field(min_length=1, max_length=500)
    experience: str | None = Field(default=None, max_length=4000)


class StaffApplicationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    applicant_id: uuid.UUID
    applicant_name: str
    organization_id: uuid.UUID
    organization_name: str
    desired_title: str
    cv_url: str | None
    experience: str | None
    status: ApplicationStatus
    rejection_reason: str | None
    reviewed_at: datetime | None
    created_at: datetime


class ApplicationReject(BaseModel):
    reason: str | None = Field(default=None, max_length=1000)


class BusinessApplicationCreate(BaseModel):
    business_name: str = Field(min_length=1, max_length=255)
    business_type: str = Field(min_length=1, max_length=100)
    contact_phone: str | None = Field(default=None, max_length=32)
    cv_url: str = Field(min_length=1, max_length=500)
    experience: str | None = Field(default=None, max_length=4000)


class BusinessApplicationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    applicant_id: uuid.UUID
    applicant_name: str
    business_name: str
    business_type: str
    contact_phone: str | None
    cv_url: str | None
    experience: str | None
    status: ApplicationStatus
    rejection_reason: str | None
    created_organization_id: uuid.UUID | None
    reviewed_at: datetime | None
    created_at: datetime
