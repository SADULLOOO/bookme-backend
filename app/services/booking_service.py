import calendar
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.booking import Booking
from app.models.branch import Branch
from app.models.enums import BookingStatus, DepositStatus
from app.models.organization import Organization
from app.models.service import Service
from app.models.staff import StaffProfile, StaffService
from app.models.user import User
from app.schemas.booking import BookingCreate, RecurrenceFrequency, RecurringBookingCreate
from app.services import payment_service, waitlist_service


class _BookingInputs:
    def __init__(self, service: Service, staff: StaffProfile, assignment: StaffService):
        self.duration_minutes = assignment.duration_override_minutes or service.duration_minutes
        self.buffer_before = service.buffer_before_minutes
        self.buffer_after = service.buffer_after_minutes
        self.deposit_amount = service.deposit_amount
        self.currency = service.currency


async def _validate_booking_inputs(
    db: AsyncSession, organization_id: uuid.UUID, branch_id: uuid.UUID, service_id: uuid.UUID, staff_id: uuid.UUID
) -> _BookingInputs:
    result = await db.execute(select(Branch).where(Branch.id == branch_id, Branch.organization_id == organization_id))
    if result.scalar_one_or_none() is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Branch not found")

    result = await db.execute(select(Service).where(Service.id == service_id, Service.organization_id == organization_id))
    service = result.scalar_one_or_none()
    if service is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Service not found")

    result = await db.execute(select(StaffProfile).where(StaffProfile.id == staff_id))
    staff = result.scalar_one_or_none()
    if staff is None or staff.branch_id != branch_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Staff member not found at this branch")

    result = await db.execute(
        select(StaffService).where(StaffService.staff_id == staff_id, StaffService.service_id == service_id)
    )
    assignment = result.scalar_one_or_none()
    if assignment is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="This staff member does not perform this service"
        )

    return _BookingInputs(service, staff, assignment)


async def create_booking(
    db: AsyncSession, organization_id: uuid.UUID, client: User, data: BookingCreate
) -> tuple[Booking, str | None]:
    inputs = await _validate_booking_inputs(db, organization_id, data.branch_id, data.service_id, data.staff_id)

    if data.start_time <= datetime.now(timezone.utc):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Start time must be in the future")

    requires_deposit = inputs.deposit_amount is not None and inputs.deposit_amount > 0
    end_time = data.start_time + timedelta(minutes=inputs.duration_minutes)
    booking = Booking(
        organization_id=organization_id,
        branch_id=data.branch_id,
        service_id=data.service_id,
        staff_id=data.staff_id,
        client_id=client.id,
        start_time=data.start_time,
        end_time=end_time,
        buffer_before_minutes=inputs.buffer_before,
        buffer_after_minutes=inputs.buffer_after,
        blocked_start=data.start_time - timedelta(minutes=inputs.buffer_before),
        blocked_end=end_time + timedelta(minutes=inputs.buffer_after),
        notes=data.notes,
        # Deposit-required bookings stay PENDING (and still hold the slot,
        # since the EXCLUDE constraint only ignores CANCELLED/NO_SHOW) until
        # the Stripe webhook confirms payment.
        status=BookingStatus.PENDING if requires_deposit else BookingStatus.CONFIRMED,
        deposit_amount=inputs.deposit_amount if requires_deposit else None,
        deposit_currency=inputs.currency if requires_deposit else None,
        deposit_status=DepositStatus.PENDING if requires_deposit else DepositStatus.NOT_REQUIRED,
    )
    db.add(booking)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This time slot is no longer available")
    await db.refresh(booking)

    client_secret: str | None = None
    if requires_deposit:
        try:
            intent = await payment_service.create_deposit_intent(
                str(booking.id), inputs.deposit_amount, inputs.currency, client.email
            )
            booking.stripe_payment_intent_id = intent.id
            await db.commit()
            await db.refresh(booking)
            client_secret = intent.client_secret
        except Exception:
            # Payment provider failed — release the slot rather than leave a
            # dangling PENDING booking that blocks it forever.
            await db.delete(booking)
            await db.commit()
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY, detail="Could not start payment for this booking"
            )
    else:
        await waitlist_service.mark_converted_if_matching(db, booking)

    return booking, client_secret


def _add_months(dt: datetime, months: int) -> datetime:
    month_index = dt.month - 1 + months
    year = dt.year + month_index // 12
    month = month_index % 12 + 1
    day = min(dt.day, calendar.monthrange(year, month)[1])
    return dt.replace(year=year, month=month, day=day)


def _occurrence_start(base: datetime, frequency: RecurrenceFrequency, index: int) -> datetime:
    if frequency == RecurrenceFrequency.WEEKLY:
        return base + timedelta(weeks=index)
    if frequency == RecurrenceFrequency.BIWEEKLY:
        return base + timedelta(weeks=2 * index)
    if frequency == RecurrenceFrequency.MONTHLY:
        return _add_months(base, index)
    raise ValueError(f"Unknown frequency: {frequency}")


async def create_recurring_bookings(
    db: AsyncSession, organization_id: uuid.UUID, client: User, data: RecurringBookingCreate
) -> tuple[uuid.UUID, list[Booking], list[dict]]:
    inputs = await _validate_booking_inputs(db, organization_id, data.branch_id, data.service_id, data.staff_id)

    if data.start_time <= datetime.now(timezone.utc):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Start time must be in the future")

    series_id = uuid.uuid4()
    created: list[Booking] = []
    failed: list[dict] = []

    for i in range(data.occurrences):
        occurrence_start = _occurrence_start(data.start_time, data.frequency, i)
        occurrence_end = occurrence_start + timedelta(minutes=inputs.duration_minutes)

        booking = Booking(
            organization_id=organization_id,
            branch_id=data.branch_id,
            service_id=data.service_id,
            staff_id=data.staff_id,
            client_id=client.id,
            series_id=series_id,
            start_time=occurrence_start,
            end_time=occurrence_end,
            buffer_before_minutes=inputs.buffer_before,
            buffer_after_minutes=inputs.buffer_after,
            blocked_start=occurrence_start - timedelta(minutes=inputs.buffer_before),
            blocked_end=occurrence_end + timedelta(minutes=inputs.buffer_after),
            notes=data.notes,
            status=BookingStatus.CONFIRMED,
        )
        db.add(booking)
        try:
            await db.commit()
            await db.refresh(booking)
            created.append(booking)
        except IntegrityError:
            await db.rollback()
            failed.append({"start_time": occurrence_start, "reason": "This time slot is no longer available"})

    return series_id, created, failed


async def list_bookings_for_client(
    db: AsyncSession, organization_id: uuid.UUID, client_id: uuid.UUID
) -> list[Booking]:
    result = await db.execute(
        select(Booking)
        .where(Booking.organization_id == organization_id, Booking.client_id == client_id)
        .order_by(Booking.start_time)
    )
    return list(result.scalars().all())


async def list_bookings_for_client_everywhere(db: AsyncSession, client_id: uuid.UUID) -> list[tuple[Booking, Organization]]:
    """Every booking this person has ever made as a customer, across the
    whole platform — deliberately not scoped by their current
    OrganizationMembership role anywhere. A membership is one row per
    (user, org): booking at a business you own/staff/admin doesn't grant a
    second, client-flavored membership, so a role-based query would never
    find it. This just asks "did they book it", nothing about who they are
    at that business today."""
    result = await db.execute(
        select(Booking, Organization)
        .join(Organization, Booking.organization_id == Organization.id)
        .where(Booking.client_id == client_id)
        .order_by(Booking.start_time.desc())
    )
    return [(row[0], row[1]) for row in result.all()]


async def list_bookings_for_org(
    db: AsyncSession, organization_id: uuid.UUID, staff_id: uuid.UUID | None = None
) -> list[Booking]:
    stmt = select(Booking).where(Booking.organization_id == organization_id)
    if staff_id is not None:
        stmt = stmt.where(Booking.staff_id == staff_id)
    stmt = stmt.order_by(Booking.start_time)
    result = await db.execute(stmt)
    return list(result.scalars().all())


async def get_booking_or_404(db: AsyncSession, organization_id: uuid.UUID, booking_id: uuid.UUID) -> Booking:
    result = await db.execute(
        select(Booking).where(Booking.id == booking_id, Booking.organization_id == organization_id)
    )
    booking = result.scalar_one_or_none()
    if booking is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking not found")
    return booking


async def cancel_booking(
    db: AsyncSession, organization_id: uuid.UUID, booking_id: uuid.UUID, reason: str | None
) -> Booking:
    booking = await get_booking_or_404(db, organization_id, booking_id)
    if booking.status in (BookingStatus.CANCELLED, BookingStatus.COMPLETED, BookingStatus.NO_SHOW):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Booking cannot be cancelled")
    booking.status = BookingStatus.CANCELLED
    booking.cancellation_reason = reason
    booking.cancelled_at = datetime.now(timezone.utc)

    if booking.deposit_status == DepositStatus.PAID and booking.stripe_payment_intent_id:
        try:
            await payment_service.refund_deposit(booking.stripe_payment_intent_id)
            booking.deposit_status = DepositStatus.REFUNDED
        except Exception:
            # Don't block the cancellation itself on a refund hiccup — the
            # deposit stays PAID and needs manual follow-up via Stripe's dashboard.
            pass

    await db.commit()
    await db.refresh(booking)
    return booking


async def complete_booking(db: AsyncSession, organization_id: uuid.UUID, booking_id: uuid.UUID) -> Booking:
    booking = await get_booking_or_404(db, organization_id, booking_id)
    if booking.status != BookingStatus.CONFIRMED:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Only a confirmed booking can be marked completed")
    booking.status = BookingStatus.COMPLETED
    await db.commit()
    await db.refresh(booking)
    return booking


async def list_cancellable_series_bookings(
    db: AsyncSession, organization_id: uuid.UUID, series_id: uuid.UUID
) -> list[Booking]:
    result = await db.execute(
        select(Booking).where(
            Booking.organization_id == organization_id,
            Booking.series_id == series_id,
            Booking.status == BookingStatus.CONFIRMED,
            Booking.start_time > datetime.now(timezone.utc),
        )
    )
    return list(result.scalars().all())


async def cancel_series(
    db: AsyncSession, organization_id: uuid.UUID, series_id: uuid.UUID, reason: str | None
) -> list[Booking]:
    bookings = await list_cancellable_series_bookings(db, organization_id, series_id)
    now = datetime.now(timezone.utc)
    for booking in bookings:
        booking.status = BookingStatus.CANCELLED
        booking.cancellation_reason = reason
        booking.cancelled_at = now
    await db.commit()
    for booking in bookings:
        await db.refresh(booking)
    return bookings
