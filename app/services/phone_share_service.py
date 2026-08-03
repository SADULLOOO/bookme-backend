import uuid
from datetime import datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.booking import Booking
from app.models.enums import NotificationKind, PhoneShareStatus
from app.models.membership import OrganizationMembership
from app.models.phone_share import PhoneShareRequest
from app.models.staff import StaffProfile
from app.models.user import User
from app.schemas.phone_share import ClientPhoneOut
from app.services import notification_hub


async def request_phone_share(
    db: AsyncSession, organization_id: uuid.UUID, staff_id: uuid.UUID, booking_id: uuid.UUID | None
) -> PhoneShareRequest:
    client_id: uuid.UUID
    if booking_id is not None:
        booking = await db.get(Booking, booking_id)
        if (
            booking is None
            or booking.organization_id != organization_id
            or booking.staff_id != staff_id
        ):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking not found")
        client_id = booking.client_id
    else:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="booking_id is required")

    existing = await db.scalar(
        select(PhoneShareRequest).where(
            PhoneShareRequest.organization_id == organization_id,
            PhoneShareRequest.staff_id == staff_id,
            PhoneShareRequest.client_id == client_id,
            PhoneShareRequest.status != PhoneShareStatus.DECLINED,
        )
    )
    if existing is not None:
        # Already pending or already approved — no need to ask again.
        return existing

    staff_row = await db.execute(
        select(StaffProfile, OrganizationMembership, User.full_name)
        .join(OrganizationMembership, OrganizationMembership.id == StaffProfile.membership_id)
        .join(User, User.id == OrganizationMembership.user_id)
        .where(StaffProfile.id == staff_id)
    )
    row = staff_row.one_or_none()
    staff_name = row[2] if row else "Your specialist"

    request = PhoneShareRequest(
        organization_id=organization_id, staff_id=staff_id, client_id=client_id, booking_id=booking_id
    )
    db.add(request)
    await db.commit()
    await db.refresh(request)

    await notification_hub.push(
        db,
        client_id,
        NotificationKind.PHONE_SHARE_REQUESTED,
        f"{staff_name} wants your phone number",
        "Share it so they can reach you about your booking?",
        title_key="notif.phoneShareRequested.title",
        body_key="notif.phoneShareRequested.body",
        params={"staff": staff_name, "request_id": str(request.id)},
    )
    return request


async def respond_to_request(
    db: AsyncSession, request_id: uuid.UUID, current_user_id: uuid.UUID, approve: bool
) -> PhoneShareRequest:
    request = await db.get(PhoneShareRequest, request_id)
    if request is None or request.client_id != current_user_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Request not found")
    if request.status != PhoneShareStatus.PENDING:
        return request

    request.status = PhoneShareStatus.APPROVED if approve else PhoneShareStatus.DECLINED
    request.responded_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(request)

    staff_row = await db.execute(
        select(OrganizationMembership.user_id)
        .join(StaffProfile, StaffProfile.membership_id == OrganizationMembership.id)
        .where(StaffProfile.id == request.staff_id)
    )
    staff_user_id = staff_row.scalar_one_or_none()
    if staff_user_id is not None:
        await notification_hub.push(
            db,
            staff_user_id,
            NotificationKind.PHONE_SHARE_RESPONDED,
            "Phone number request answered",
            "Approved" if approve else "Declined",
            title_key="notif.phoneShareResponded.title",
            body_key="notif.phoneShareResponded.body." + ("approved" if approve else "declined"),
        )
    return request


async def list_my_pending_requests(db: AsyncSession, client_id: uuid.UUID) -> list[PhoneShareRequest]:
    result = await db.execute(
        select(PhoneShareRequest).where(
            PhoneShareRequest.client_id == client_id, PhoneShareRequest.status == PhoneShareStatus.PENDING
        )
    )
    return list(result.scalars().all())


async def list_my_outgoing_requests(
    db: AsyncSession, organization_id: uuid.UUID, staff_id: uuid.UUID
) -> list[PhoneShareRequest]:
    result = await db.execute(
        select(PhoneShareRequest).where(
            PhoneShareRequest.organization_id == organization_id, PhoneShareRequest.staff_id == staff_id
        )
    )
    return list(result.scalars().all())


async def get_client_phone(
    db: AsyncSession, organization_id: uuid.UUID, staff_id: uuid.UUID, client_id: uuid.UUID
) -> ClientPhoneOut:
    approved = await db.scalar(
        select(PhoneShareRequest.id).where(
            PhoneShareRequest.organization_id == organization_id,
            PhoneShareRequest.staff_id == staff_id,
            PhoneShareRequest.client_id == client_id,
            PhoneShareRequest.status == PhoneShareStatus.APPROVED,
        )
    )
    if approved is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Client hasn't shared their phone number")
    phone = await db.scalar(select(User.phone).where(User.id == client_id))
    return ClientPhoneOut(client_id=client_id, phone=phone)
