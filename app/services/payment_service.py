from decimal import Decimal

import stripe
from fastapi import HTTPException, status
from starlette.concurrency import run_in_threadpool

from app.core.config import settings


def _configure() -> None:
    if not settings.stripe_secret_key:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Payments are not configured")
    stripe.api_key = settings.stripe_secret_key


async def create_deposit_intent(booking_id: str, amount: Decimal, currency: str, client_email: str) -> stripe.PaymentIntent:
    """stripe-python's default HTTP client is blocking, so the call is pushed
    to a thread pool to avoid stalling the async event loop."""
    _configure()
    return await run_in_threadpool(
        stripe.PaymentIntent.create,
        amount=int(amount * 100),
        currency=currency.lower(),
        receipt_email=client_email,
        metadata={"booking_id": booking_id},
        automatic_payment_methods={"enabled": True},
    )


async def refund_deposit(payment_intent_id: str) -> None:
    _configure()
    await run_in_threadpool(stripe.Refund.create, payment_intent=payment_intent_id)


def construct_webhook_event(payload: bytes, signature: str) -> stripe.Event:
    if not settings.stripe_webhook_secret:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Stripe webhook is not configured")
    try:
        return stripe.Webhook.construct_event(payload, signature, settings.stripe_webhook_secret)
    except (ValueError, stripe.SignatureVerificationError):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid webhook signature")
