import json
import uuid
from datetime import date as date_type

import anthropic
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.booking import Booking
from app.models.membership import OrganizationMembership
from app.models.service import Service
from app.models.staff import StaffProfile, StaffService
from app.models.user import User
from app.schemas.booking import BookingCreate
from app.services import availability_service, booking_service

MODEL = "claude-sonnet-4-5"
MAX_TOOL_ROUNDTRIPS = 5

SYSTEM_PROMPT = (
    "You are BookMe's booking assistant for this business. Help the customer find a service, pick a staff "
    "member, check available times, and book an appointment — all through natural conversation. Always check "
    "real availability with the tools before proposing a time; never invent times. Confirm the service, staff "
    "member, and exact time back to the customer before calling create_booking. Keep replies short and "
    "friendly. Show times to the customer in plain, readable language (e.g. \"Tuesday at 2:30 PM\"), not raw "
    "ISO timestamps."
)

TOOLS = [
    {
        "name": "list_services",
        "description": "List the bookable services this business offers, with id, name, duration, and price.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "list_staff_for_service",
        "description": "List staff members (id, name, branch_id) who can perform a given service.",
        "input_schema": {
            "type": "object",
            "properties": {"service_id": {"type": "string", "description": "UUID of the service"}},
            "required": ["service_id"],
        },
    },
    {
        "name": "check_availability",
        "description": "Get available start times (ISO 8601, UTC) for a staff member performing a service on a given date.",
        "input_schema": {
            "type": "object",
            "properties": {
                "staff_id": {"type": "string"},
                "service_id": {"type": "string"},
                "date": {"type": "string", "description": "YYYY-MM-DD"},
            },
            "required": ["staff_id", "service_id", "date"],
        },
    },
    {
        "name": "create_booking",
        "description": (
            "Book the appointment. Only call this after the customer has explicitly confirmed the service, "
            "staff member, and exact start_time."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "branch_id": {"type": "string"},
                "service_id": {"type": "string"},
                "staff_id": {"type": "string"},
                "start_time": {"type": "string", "description": "ISO 8601 datetime, e.g. 2026-08-05T14:30:00Z"},
            },
            "required": ["branch_id", "service_id", "staff_id", "start_time"],
        },
    },
]


async def _tool_list_services(db: AsyncSession, organization_id: uuid.UUID) -> list[dict]:
    result = await db.execute(
        select(Service).where(Service.organization_id == organization_id, Service.is_active.is_(True))
    )
    return [
        {
            "id": str(s.id),
            "name": s.name,
            "branch_id": str(s.branch_id) if s.branch_id else None,
            "duration_minutes": s.duration_minutes,
            "price": str(s.price),
            "currency": s.currency,
        }
        for s in result.scalars().all()
    ]


async def _tool_list_staff_for_service(db: AsyncSession, organization_id: uuid.UUID, service_id: uuid.UUID) -> list[dict]:
    result = await db.execute(
        select(StaffProfile, User)
        .join(StaffService, StaffService.staff_id == StaffProfile.id)
        .join(OrganizationMembership, StaffProfile.membership_id == OrganizationMembership.id)
        .join(User, OrganizationMembership.user_id == User.id)
        .where(StaffService.service_id == service_id, OrganizationMembership.organization_id == organization_id)
    )
    return [
        {"id": str(staff.id), "name": user.full_name, "branch_id": str(staff.branch_id)}
        for staff, user in result.all()
    ]


async def _tool_check_availability(
    db: AsyncSession, organization_id: uuid.UUID, staff_id: uuid.UUID, service_id: uuid.UUID, date_str: str
) -> dict:
    target_date = date_type.fromisoformat(date_str)
    slots = await availability_service.get_available_slots(db, organization_id, staff_id, service_id, target_date)
    return {"slots": [s.isoformat() for s in slots]}


async def _dispatch_tool(
    db: AsyncSession, organization_id: uuid.UUID, client: User, name: str, tool_input: dict
):
    if name == "list_services":
        return await _tool_list_services(db, organization_id)
    if name == "list_staff_for_service":
        return await _tool_list_staff_for_service(db, organization_id, uuid.UUID(tool_input["service_id"]))
    if name == "check_availability":
        return await _tool_check_availability(
            db, organization_id, uuid.UUID(tool_input["staff_id"]), uuid.UUID(tool_input["service_id"]), tool_input["date"]
        )
    if name == "create_booking":
        data = BookingCreate(
            branch_id=uuid.UUID(tool_input["branch_id"]),
            service_id=uuid.UUID(tool_input["service_id"]),
            staff_id=uuid.UUID(tool_input["staff_id"]),
            start_time=tool_input["start_time"],
        )
        return await booking_service.create_booking(db, organization_id, client, data)
    raise ValueError(f"Unknown tool: {name}")


async def chat(
    db: AsyncSession, organization_id: uuid.UUID, client: User, message: str, history: list[dict]
) -> tuple[str, Booking | None]:
    if not settings.anthropic_api_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="AI booking assistant is not configured"
        )

    ai_client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key)
    messages: list[dict] = [{"role": h["role"], "content": h["content"]} for h in history]
    messages.append({"role": "user", "content": message})

    created_booking: Booking | None = None

    for _ in range(MAX_TOOL_ROUNDTRIPS):
        response = await ai_client.messages.create(
            model=MODEL, max_tokens=1024, system=SYSTEM_PROMPT, tools=TOOLS, messages=messages
        )

        if response.stop_reason != "tool_use":
            reply_text = "".join(block.text for block in response.content if block.type == "text")
            return reply_text, created_booking

        messages.append({"role": "assistant", "content": response.content})
        tool_results = []
        for block in response.content:
            if block.type != "tool_use":
                continue
            try:
                result = await _dispatch_tool(db, organization_id, client, block.name, block.input)
                if block.name == "create_booking":
                    booking, client_secret = result
                    created_booking = booking
                    result = {
                        "status": "pending_payment" if client_secret else "confirmed",
                        "booking_id": str(booking.id),
                        "start_time": booking.start_time.isoformat(),
                    }
                    if client_secret:
                        result["note"] = (
                            "This service requires a deposit. Tell the customer their booking is held but "
                            "needs payment to be confirmed — they'll complete it in the app."
                        )
            except HTTPException as exc:
                result = {"error": exc.detail}
            except Exception as exc:  # noqa: BLE001 — surfaced to the model as a tool error, not a crash
                result = {"error": str(exc)}

            tool_results.append(
                {"type": "tool_result", "tool_use_id": block.id, "content": json.dumps(result, default=str)}
            )

        messages.append({"role": "user", "content": tool_results})

    return "Sorry, I had trouble completing that — could you try again?", created_booking
