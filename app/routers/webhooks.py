import uuid

from fastapi import APIRouter, Header, Request, status

from app.core.database import AsyncSessionLocal
from app.models.booking import Booking
from app.models.enums import BookingStatus, DepositStatus
from app.services import notification_service, payment_service

router = APIRouter(prefix="/webhooks", tags=["webhooks"])


@router.post("/stripe", status_code=status.HTTP_200_OK)
async def stripe_webhook(request: Request, stripe_signature: str = Header(default="")):
    payload = await request.body()
    event = payment_service.construct_webhook_event(payload, stripe_signature)

    intent = event["data"]["object"]
    booking_id_str = intent.get("metadata", {}).get("booking_id")
    if not booking_id_str:
        return {"received": True}

    async with AsyncSessionLocal() as db:
        booking = await db.get(Booking, uuid.UUID(booking_id_str))
        if booking is None:
            return {"received": True}

        if event["type"] == "payment_intent.succeeded":
            booking.deposit_status = DepositStatus.PAID
            booking.status = BookingStatus.CONFIRMED
            await db.commit()
            await notification_service.notify_booking_created(booking.id)
        elif event["type"] == "payment_intent.payment_failed":
            booking.deposit_status = DepositStatus.FAILED
            await db.commit()

    return {"received": True}
