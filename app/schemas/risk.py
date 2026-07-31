import uuid

from pydantic import BaseModel


class NoShowRiskOut(BaseModel):
    client_id: uuid.UUID
    score: float
    label: str
    total_past_bookings: int
    no_show_count: int
    cancelled_count: int
