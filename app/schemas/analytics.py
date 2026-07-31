import uuid
from datetime import date
from decimal import Decimal

from pydantic import BaseModel


class RevenueByCurrency(BaseModel):
    currency: str
    amount: Decimal


class HourlyBookingCount(BaseModel):
    hour: int
    count: int


class StaffUtilization(BaseModel):
    staff_id: uuid.UUID
    staff_name: str
    booking_count: int
    total_minutes: int


class AnalyticsOverview(BaseModel):
    from_date: date
    to_date: date
    total_bookings: int
    completed_count: int
    cancelled_count: int
    no_show_count: int
    no_show_rate: float
    revenue: list[RevenueByCurrency]
    busiest_hours: list[HourlyBookingCount]
    staff_utilization: list[StaffUtilization]
