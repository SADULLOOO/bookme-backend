from datetime import datetime

from pydantic import BaseModel


class AvailabilityResponse(BaseModel):
    slots: list[datetime]
