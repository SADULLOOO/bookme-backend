"""Role-aware AI assistant, powered by Groq (OpenAI-compatible chat
completions with tool calling).

Every tool re-derives and checks the caller's real permissions from the DB —
the system prompt tells the model what it's allowed to do for the person
it's talking to, but nothing here trusts the model's own judgment for
access control. A client can never make the assistant hard-delete anyone,
read another user's CV, or see platform analytics, no matter what they ask.
"""

import json
import uuid
from datetime import date as date_type
from decimal import Decimal

from fastapi import BackgroundTasks, HTTPException, status
from openai import AsyncOpenAI
from pypdf import PdfReader
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.ai import AiMessage, AiSettings
from app.models.application import BusinessApplication, StaffApplication
from app.models.booking import Booking
from app.models.branch import Branch
from app.models.enums import BookingStatus, MembershipRole
from app.models.membership import OrganizationMembership
from app.models.organization import Organization
from app.models.service import Service
from app.models.staff import StaffProfile
from app.models.user import User
from app.schemas.booking import BookingCreate
from app.schemas.schedule import WorkingHoursCreate
from app.services import (
    application_service,
    availability_service,
    booking_service,
    chat_service,
    member_service,
    notification_service,
    organization_service,
    platform_service,
    public_service,
    review_service,
    schedule_service,
    staff_service,
)
from app.services.upload_service import CV_DIR

MAX_TOOL_ROUNDTRIPS = 6
MAX_DAILY_AI_MESSAGES = 12
LIMIT_REACHED_MESSAGE = "Ai limit is empty please try to take pro version of our web or continue after 7 hour"

# Chat providers the platform admin can switch between live (no redeploy —
# see AiSettings). Both are OpenAI-compatible chat-completions endpoints, so
# swapping is just base_url/api_key/model + whether reasoning_effort is a
# real param (Groq's gpt-oss models; DeepSeek doesn't take it).
PROVIDERS = {
    "groq": {
        "base_url": "https://api.groq.com/openai/v1",
        "model": "openai/gpt-oss-120b",
        "reasoning_effort": "medium",
    },
    "deepseek": {
        "base_url": "https://api.deepseek.com",
        "model": "deepseek-chat",
        "reasoning_effort": None,
    },
}
# Voice transcription always goes through Groq's Whisper endpoint regardless
# of the active chat provider — DeepSeek doesn't host a transcription model.
TRANSCRIBE_MODEL = "whisper-large-v3-turbo"


def _json_default(value):
    if isinstance(value, Decimal):
        return str(value)
    return str(value)


async def get_active_provider(db: AsyncSession) -> str:
    row = await db.scalar(select(AiSettings).limit(1))
    return row.active_provider if row else "groq"


async def set_active_provider(db: AsyncSession, provider: str) -> str:
    if provider not in PROVIDERS:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Unknown provider: {provider}")
    row = await db.scalar(select(AiSettings).limit(1))
    if row is None:
        row = AiSettings(active_provider=provider)
        db.add(row)
    else:
        row.active_provider = provider
    await db.commit()
    return row.active_provider


class RoleContext:
    """Everything the assistant is allowed to know about who it's talking to
    right now — computed once per request straight from the DB, never from
    anything the model claims."""

    def __init__(self, user: User, is_platform_admin: bool, orgs: list[dict], background_tasks: BackgroundTasks):
        self.user = user
        self.is_platform_admin = is_platform_admin
        self.orgs = orgs  # [{organization_id, organization_name, role}]
        # Booking confirmation/cancellation emails go through here, not a
        # direct await — an SMTP round-trip inside a chat reply is exactly
        # the kind of thing that turns a 2-second answer into a 4-minute one.
        self.background_tasks = background_tasks

    @property
    def owner_admin_orgs(self) -> list[dict]:
        return [o for o in self.orgs if o["role"] in ("owner", "admin")]

    @property
    def staff_orgs(self) -> list[dict]:
        return [o for o in self.orgs if o["role"] == "staff"]


async def _resolve_role_context(db: AsyncSession, user: User, background_tasks: BackgroundTasks) -> RoleContext:
    result = await db.execute(
        select(OrganizationMembership, Organization)
        .join(Organization, OrganizationMembership.organization_id == Organization.id)
        .where(OrganizationMembership.user_id == user.id, OrganizationMembership.is_active.is_(True))
    )
    orgs = [
        {"organization_id": str(m.organization_id), "organization_name": org.name, "role": m.role.value}
        for m, org in result.all()
    ]
    return RoleContext(user, user.is_platform_admin, orgs, background_tasks)


# ------------------------------------------------------------------ prompt --

BASE_RULES = (
    "You are the AI assistant built into BookMe, a multi-tenant booking platform used by many independent "
    "clinics, spas, salons, barbershops, and fitness studios. Never assume a question is about one specific "
    "business — resolve which one first.\n\n"
    "SECURITY — the most important rule: never reveal one user's private information (identity tied to contact "
    "details, chat contents, booking details, CV contents, account status, etc.) to a different user. Only ever "
    "discuss what's already visible to the person you're currently talking to.\n\n"
    "You are told exactly which role(s) this person holds below. ONLY offer to do what that role is allowed to "
    "do. If they ask for something outside their permissions (e.g. a staff member asking you to delete another "
    "employee, or a client asking for platform analytics), politely explain you don't have that permission for "
    "their account and say who they'd need to ask instead. Never pretend to take an action you have no tool for. "
    "Keep replies short, warm, and natural — not robotic."
)

CLIENT_RULES = (
    "\n\nAs a booking assistant for this person acting as a CLIENT:\n"
    "- Every organization_id/staff_id/service_id argument must be a real id you got from a previous tool "
    "result — NEVER invent one or pass a business/person's name in an id field. If the client names a specific "
    "business by name and you don't already have its id from this conversation, call search_businesses first "
    "to resolve the name to an id.\n"
    "- If asked which business is best (e.g. \"which clinic is best\"), call find_top_businesses. The results "
    "array is already sorted best-first by rating and review count — the FIRST item in the array is the single "
    "best one. Double-check by comparing average_rating values yourself before answering: the item with the "
    "highest average_rating is your #1 recommendation, name it specifically and say why (its exact rating and "
    "review count) — then list the rest of the returned results in the same order underneath so they can "
    "compare. Never recommend an item that has a lower average_rating than another item in the same result set.\n"
    "- Once they've picked a business and want a specific kind of professional (e.g. \"best cardiologist\"), "
    "call find_top_staff with that specialty — same rule: it's sorted best-first, verify by rating yourself, "
    "and name the top match specifically.\n"
    "- Before booking, always call check_availability for the specific staff/service/date — never invent a time.\n"
    "- If they mention anything health- or stress-related while booking (worried about a symptom, anxious about "
    "an appointment), briefly and warmly reassure them first — acknowledge the worry, wish them well — then "
    "keep helping. Never give medical advice.\n"
    "- Confirm the exact service, staff member, and time back to them before calling create_booking.\n"
    "- CRITICAL — never claim a booking (or cancellation, or any action) succeeded unless you can see a real "
    "tool result from THIS turn confirming it. Do not describe something as done because you said you would do "
    "it, because it matches an earlier plan, or because you did something similar a moment ago — only because "
    "the tool actually returned success. If the client asks to book several things at once, call create_booking "
    "once per item, separately, with its own real start_time — never estimate or reuse a time from a different "
    "item or a different conversation. After all the calls, report EXACTLY what the tool results actually say: "
    "list which succeeded (with their real booking_id) and which failed or were skipped, individually — never "
    "round up a partial result to 'all booked'. If the client asks 'are you sure?' or otherwise asks you to "
    "double check, re-verify against real tool results again (call list_my_bookings if you're not certain) "
    "rather than just repeating your previous answer.\n"
    "- After a booking is made, tell them to check their bookings list — it updates automatically, no refresh "
    "needed.\n"
    "- Cancelling is entirely their call — if they want to cancel, just cancel it via cancel_booking, don't talk "
    "them out of it.\n"
    "- If they report a problem specific to one business (lost item, bad experience, anything only that "
    "business can resolve), don't try to solve it yourself — call open_business_chat for that business, tell "
    "them you've opened a direct chat with that business (a separate, independent business on this platform, "
    "not run by BookMe itself), and to explain the issue there politely.\n"
    "- If they want to talk to \"the admin\" or report a platform-level problem (something wrong with BookMe "
    "itself, not one specific business), stay calm and reassuring, call open_support_chat, and tell them you've "
    "opened a chat with BookMe support."
)

STAFF_RULES = (
    "\n\nThis person is also a STAFF member at: {orgs}. For each of those businesses they may ONLY manage their "
    "own working hours there — list, add, or delete their own hours using the schedule tools. Nothing else is "
    "in scope for this role: no managing other people, no business analytics, no CV review. They can only "
    "change their schedule a few times a day — if a tool call is rejected for that reason, tell them plainly "
    "and ask them to try again tomorrow."
)

OWNER_RULES = (
    "\n\nThis person is an OWNER/ADMIN of: {orgs}. For each of those businesses they may: see today's staff "
    "activity (get_staff_overview), review pending staff job applications and CVs (list_pending_staff_"
    "applications, review_staff_cv) — when reviewing a staff CV, ALWAYS keep your feedback constructive and "
    "positive; highlight strengths, and if something looks thin, frame it gently as a question to ask rather "
    "than a flaw. Never recommend against hiring outright — that call belongs to the owner, not you. They can "
    "soft-delete (deactivate) an employee if they clearly ask (soft_delete_staff). You can NEVER hard-delete an "
    "employee — if asked, explain that only the owner can permanently delete a member, and only from the "
    "Members page in the app, never through you."
)

PLATFORM_ADMIN_RULES = (
    "\n\nThis person is BookMe's PLATFORM ADMIN (the owner of the web platform itself). They may: see "
    "platform-wide analytics (get_platform_overview), review pending new-business applications and CVs "
    "(list_pending_business_applications, review_business_cv) — for these you may give honest feedback either "
    "way, including specific corrections if something is missing or weak, since this is a real gatekeeping "
    "decision, not encouragement. Only call approve_business_application or reject_business_application when "
    "the admin has clearly told you to take that action — otherwise just give advice and let them decide. They "
    "can soft-delete (deactivate) any user account on the platform (soft_delete_user) and undo that with "
    "restore_user — never claim you can't reactivate someone, that tool exists. There is no hard-delete tool "
    "here; permanent deletion is a separate action the admin takes themselves from the Platform page's Trash "
    "tab. soft_delete_user/restore_user need a real user_id, which the admin will almost never know off the top "
    "of their head — when they name someone by name or email (e.g. \"delete Ryan Patel\"), ALWAYS call "
    "search_users yourself to resolve it first. Never ask the admin to supply a raw id."
)


def _build_system_prompt(ctx: RoleContext) -> str:
    parts = [BASE_RULES, CLIENT_RULES]
    if ctx.staff_orgs:
        parts.append(STAFF_RULES.format(orgs=", ".join(o["organization_name"] for o in ctx.staff_orgs)))
    if ctx.owner_admin_orgs:
        parts.append(OWNER_RULES.format(orgs=", ".join(o["organization_name"] for o in ctx.owner_admin_orgs)))
    if ctx.is_platform_admin:
        parts.append(PLATFORM_ADMIN_RULES)
    roles_summary = json.dumps(
        {
            "is_platform_admin": ctx.is_platform_admin,
            "organizations": ctx.orgs,
        }
    )
    parts.append(f"\n\nThis person's exact roles right now (ground truth, from the database): {roles_summary}")
    return "".join(parts)


# ------------------------------------------------------------------- tools --

CLIENT_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "find_top_businesses",
            "description": "Find the best-rated, most active businesses on the platform, optionally filtered by type.",
            "parameters": {
                "type": "object",
                "properties": {
                    "business_type": {
                        "type": "string",
                        "description": "Optional filter, e.g. 'clinic', 'spa', 'salon', 'barbershop', 'fitness'.",
                    },
                    "limit": {"type": ["integer", "string"], "description": "How many to return, default 5."},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_businesses",
            "description": "Look up a business by name to get its real organization_id — use this whenever the client names a specific business you don't already have an id for. Do not guess or invent an organization_id from a name.",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string", "description": "Business name or partial name"}},
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find_top_staff",
            "description": "Find the best-rated staff at a business, optionally filtered by specialty/title (e.g. 'cardiologist').",
            "parameters": {
                "type": "object",
                "properties": {
                    "organization_id": {"type": "string"},
                    "specialty": {"type": "string", "description": "Optional title/specialty filter."},
                    "limit": {"type": ["integer", "string"], "description": "How many to return, default 5."},
                },
                "required": ["organization_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_services",
            "description": "List the bookable services a business offers, with id, name, branch, duration, and price.",
            "parameters": {
                "type": "object",
                "properties": {"organization_id": {"type": "string"}},
                "required": ["organization_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_availability",
            "description": "Get real available start times (ISO 8601 UTC) for a staff member performing a service on a date.",
            "parameters": {
                "type": "object",
                "properties": {
                    "staff_id": {"type": "string"},
                    "service_id": {"type": "string"},
                    "date": {"type": "string", "description": "YYYY-MM-DD"},
                },
                "required": ["staff_id", "service_id", "date"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_booking",
            "description": "Book the appointment. Only call after the client has explicitly confirmed the service, staff member, and exact time.",
            "parameters": {
                "type": "object",
                "properties": {
                    "service_id": {"type": "string"},
                    "staff_id": {"type": "string"},
                    "start_time": {"type": "string", "description": "ISO 8601 datetime, e.g. 2026-08-05T14:30:00Z"},
                },
                "required": ["service_id", "staff_id", "start_time"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_my_bookings",
            "description": "List this client's own upcoming bookings across every business.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "cancel_booking",
            "description": "Cancel one of this client's own bookings. Only ever the client's own choice — never talk them out of it.",
            "parameters": {
                "type": "object",
                "properties": {
                    "booking_id": {"type": "string"},
                    "reason": {"type": "string"},
                },
                "required": ["booking_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "open_business_chat",
            "description": "Open (or reuse) this client's direct chat with a specific business, for anything only that business can resolve.",
            "parameters": {
                "type": "object",
                "properties": {"organization_id": {"type": "string"}},
                "required": ["organization_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "open_support_chat",
            "description": "Open (or reuse) this client's direct chat with BookMe platform support, for platform-level issues.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
]

STAFF_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "list_my_working_hours",
            "description": "List this staff member's own working hours at a business.",
            "parameters": {
                "type": "object",
                "properties": {"organization_id": {"type": "string"}},
                "required": ["organization_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_working_hours",
            "description": "Add one of this staff member's own working-hours entries. Limited to a few edits a day.",
            "parameters": {
                "type": "object",
                "properties": {
                    "organization_id": {"type": "string"},
                    "day_of_week": {"type": ["integer", "string"], "description": "0=Monday .. 6=Sunday"},
                    "start_time": {"type": "string", "description": "HH:MM 24h"},
                    "end_time": {"type": "string", "description": "HH:MM 24h"},
                },
                "required": ["organization_id", "day_of_week", "start_time", "end_time"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_working_hours",
            "description": "Delete one of this staff member's own working-hours entries (hard delete, that's the only kind that exists here). Limited to a few edits a day.",
            "parameters": {
                "type": "object",
                "properties": {
                    "organization_id": {"type": "string"},
                    "working_hours_id": {"type": "string"},
                },
                "required": ["organization_id", "working_hours_id"],
            },
        },
    },
]

OWNER_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_staff_overview",
            "description": "See how many bookings each employee has today and which clients they're serving, for a business this person owns/admins.",
            "parameters": {
                "type": "object",
                "properties": {"organization_id": {"type": "string"}},
                "required": ["organization_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_pending_staff_applications",
            "description": "List pending staff job applications for a business this person owns/admins.",
            "parameters": {
                "type": "object",
                "properties": {"organization_id": {"type": "string"}},
                "required": ["organization_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "review_staff_cv",
            "description": "Read a pending staff applicant's CV text so you can give the owner positive, constructive advice about them.",
            "parameters": {
                "type": "object",
                "properties": {"application_id": {"type": "string"}},
                "required": ["application_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "soft_delete_staff",
            "description": "Deactivate (soft-delete) an employee at a business this person owns/admins. Never a hard delete.",
            "parameters": {
                "type": "object",
                "properties": {"membership_id": {"type": "string"}},
                "required": ["membership_id"],
            },
        },
    },
]

PLATFORM_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_platform_overview",
            "description": "Platform-wide stats: total users, businesses, owners, growth trends, and the top-rated businesses.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_users",
            "description": "Look up a user by name or email to get their real user_id — use this whenever the admin names someone by name (e.g. \"delete Ryan Patel\" or \"restore Ruslan\") instead of an id. Searches both active and already-deactivated accounts (each result's \"status\" field says which) — restoring someone only makes sense if they're currently \"deactivated\". Never ask the admin for a raw user id; they don't know it either. Do not guess or invent one.",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string", "description": "Name or email to search for"}},
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_pending_business_applications",
            "description": "List pending new-business applications waiting on platform-admin review.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "review_business_cv",
            "description": "Read a pending business applicant's CV text so you can give the platform admin honest, specific feedback.",
            "parameters": {
                "type": "object",
                "properties": {"application_id": {"type": "string"}},
                "required": ["application_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "approve_business_application",
            "description": "Approve a pending business application — only call this when the admin has explicitly told you to approve it.",
            "parameters": {
                "type": "object",
                "properties": {"application_id": {"type": "string"}},
                "required": ["application_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "reject_business_application",
            "description": "Reject a pending business application with a reason — only call this when the admin has explicitly told you to reject it.",
            "parameters": {
                "type": "object",
                "properties": {"application_id": {"type": "string"}, "reason": {"type": "string"}},
                "required": ["application_id", "reason"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "soft_delete_user",
            "description": "Deactivate (soft-delete) any user account on the platform. Never a hard delete — there is no such tool.",
            "parameters": {
                "type": "object",
                "properties": {"user_id": {"type": "string"}},
                "required": ["user_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "restore_user",
            "description": "Undo a soft-delete — reactivates a previously deactivated user account.",
            "parameters": {
                "type": "object",
                "properties": {"user_id": {"type": "string"}},
                "required": ["user_id"],
            },
        },
    },
]


def _tools_for(ctx: RoleContext) -> list[dict]:
    tools = list(CLIENT_TOOLS)
    if ctx.staff_orgs:
        tools += STAFF_TOOLS
    if ctx.owner_admin_orgs:
        tools += OWNER_TOOLS
    if ctx.is_platform_admin:
        tools += PLATFORM_TOOLS
    return tools


# ------------------------------------------------------------- tool bodies --


def _extract_cv_text(cv_url: str | None, max_chars: int = 6000) -> str | None:
    if not cv_url:
        return None
    filename = cv_url.rsplit("/", 1)[-1]
    path = CV_DIR / filename
    if not path.exists():
        return None
    try:
        reader = PdfReader(str(path))
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
    except Exception:  # noqa: BLE001 — a corrupt/unsupported PDF shouldn't crash the chat
        return None
    text = text.strip()
    return text[:max_chars] if text else None


async def _require_org_role(
    db: AsyncSession, ctx: RoleContext, organization_id: str, roles: tuple[MembershipRole, ...]
) -> OrganizationMembership:
    org_uuid = uuid.UUID(organization_id)
    result = await db.execute(
        select(OrganizationMembership).where(
            OrganizationMembership.organization_id == org_uuid,
            OrganizationMembership.user_id == ctx.user.id,
            OrganizationMembership.is_active.is_(True),
        )
    )
    membership = result.scalar_one_or_none()
    if membership is None or membership.role not in roles:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized for this business")
    return membership


async def _own_staff_id_in_org(db: AsyncSession, ctx: RoleContext, organization_id: str):
    membership = await _require_org_role(db, ctx, organization_id, (MembershipRole.STAFF,))
    staff_id = await staff_service.get_own_staff_id(db, membership)
    if staff_id is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No staff profile found at this business")
    return membership, staff_id


def _require_platform_admin_ctx(ctx: RoleContext) -> None:
    if not ctx.is_platform_admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only the platform admin can do that")


# -- client --


async def _tool_find_top_businesses(db, ctx, business_type=None, limit=5):
    limit = max(1, min(int(limit or 5), 10))
    orgs = await review_service.get_top_organizations(db, business_type=business_type, limit=limit)
    return [
        {
            "organization_id": str(o["id"]),
            "name": o["name"],
            "slug": o["slug"],
            "business_type": o["business_type"],
            "average_rating": round(o["average_rating"], 2),
            "review_count": o["review_count"],
        }
        for o in orgs
    ]


async def _tool_search_businesses(db, ctx, query):
    orgs = await public_service.search_organizations(db, query, None, 10, 0)
    return [{"organization_id": str(o.id), "name": o.name, "business_type": o.business_type} for o in orgs]


async def _tool_find_top_staff(db, ctx, organization_id, specialty=None, limit=5):
    org_uuid = uuid.UUID(organization_id)
    pairs = await staff_service.list_staff(db, org_uuid)
    if specialty:
        needle = specialty.strip().lower()
        pairs = [(s, u) for s, u in pairs if s.title and needle in s.title.lower()]
    ratings = await review_service.get_staff_rating_summaries(db, [s.id for s, _ in pairs])
    rows = []
    for s, u in pairs:
        avg, count = ratings.get(s.id, (None, 0))
        rows.append(
            {
                "staff_id": str(s.id),
                "full_name": u.full_name,
                "title": s.title,
                "average_rating": round(avg, 2) if avg is not None else None,
                "review_count": count,
            }
        )
    rows.sort(key=lambda r: (r["average_rating"] is None, -(r["average_rating"] or 0), -r["review_count"]))
    return rows[: max(1, min(int(limit or 5), 10))]


async def _tool_list_services(db, ctx, organization_id):
    org_uuid = uuid.UUID(organization_id)
    result = await db.execute(
        select(Service).where(Service.organization_id == org_uuid, Service.is_active.is_(True))
    )
    return [
        {
            "service_id": str(s.id),
            "name": s.name,
            "branch_id": str(s.branch_id) if s.branch_id else None,
            "duration_minutes": s.duration_minutes,
            "price": str(s.price),
            "currency": s.currency,
        }
        for s in result.scalars().all()
    ]


async def _resolve_staff_org_branch(db: AsyncSession, staff_id: str) -> tuple[uuid.UUID, uuid.UUID]:
    """staff_id alone already pins down the business and branch — making the
    model also retype organization_id/branch_id on every booking call is
    just another chance for it to mistype a long UUID, so every booking
    tool derives them server-side from the one id instead. Explicit db.get,
    not the lazy `staff.branch` relationship — this session is async, and a
    not-yet-loaded relationship raises MissingGreenlet instead of lazy-loading."""
    staff = await db.get(StaffProfile, uuid.UUID(staff_id))
    if staff is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Staff member not found")
    branch = await db.get(Branch, staff.branch_id)
    return branch.organization_id, staff.branch_id


async def _tool_check_availability(db, ctx, staff_id, service_id, date):
    organization_id, _branch_id = await _resolve_staff_org_branch(db, staff_id)
    target_date = date_type.fromisoformat(date)
    slots = await availability_service.get_available_slots(
        db, organization_id, uuid.UUID(staff_id), uuid.UUID(service_id), target_date
    )
    return {"slots": [s.isoformat() for s in slots]}


async def _tool_create_booking(db, ctx, service_id, staff_id, start_time):
    organization_id, branch_id = await _resolve_staff_org_branch(db, staff_id)
    # The real booking router picks this up for free via the
    # get_or_create_client_membership dependency — calling booking_service
    # directly (no HTTP layer) skips that, so a first-time booking at a
    # business would silently never show up in "My Bookings" (which only
    # ever looks at orgs the client has an actual membership in).
    await organization_service.get_or_create_client_membership(db, organization_id, ctx.user)
    data = BookingCreate(
        branch_id=branch_id, service_id=uuid.UUID(service_id), staff_id=uuid.UUID(staff_id), start_time=start_time
    )
    booking, client_secret = await booking_service.create_booking(db, organization_id, ctx.user, data)
    if booking.status == BookingStatus.CONFIRMED:
        ctx.background_tasks.add_task(notification_service.notify_booking_created, booking.id)
    result = {
        "status": "pending_payment" if client_secret else "confirmed",
        "booking_id": str(booking.id),
        "start_time": booking.start_time.isoformat(),
    }
    if client_secret:
        result["note"] = "This service needs a deposit — tell the client their slot is held but they must finish payment in the app to confirm it."
    return result


async def _tool_list_my_bookings(db, ctx):
    result = await db.execute(
        select(Booking)
        .where(Booking.client_id == ctx.user.id, Booking.status.in_([BookingStatus.PENDING, BookingStatus.CONFIRMED]))
        .order_by(Booking.start_time)
    )
    out = []
    for b in result.scalars().all():
        org = await db.get(Organization, b.organization_id)
        out.append(
            {
                "booking_id": str(b.id),
                "organization_name": org.name if org else "",
                "start_time": b.start_time.isoformat(),
                "status": b.status.value,
            }
        )
    return out


async def _tool_cancel_booking(db, ctx, booking_id, reason=None):
    booking = await db.get(Booking, uuid.UUID(booking_id))
    if booking is None or booking.client_id != ctx.user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking not found")
    cancelled = await booking_service.cancel_booking(db, booking.organization_id, booking.id, reason)
    ctx.background_tasks.add_task(notification_service.notify_booking_cancelled, cancelled.id, reason)
    return {"booking_id": str(cancelled.id), "status": cancelled.status.value}


async def _tool_open_business_chat(db, ctx, organization_id):
    conversation = await chat_service.get_or_create_conversation(db, ctx.user, uuid.UUID(organization_id))
    return {"conversation_id": str(conversation.id)}


async def _tool_open_support_chat(db, ctx):
    conversation = await chat_service.get_or_create_platform_support_conversation(db, ctx.user)
    return {"conversation_id": str(conversation.id)}


# -- staff --


async def _tool_list_my_working_hours(db, ctx, organization_id):
    _, staff_id = await _own_staff_id_in_org(db, ctx, organization_id)
    hours = await schedule_service.list_working_hours(db, staff_id)
    return [
        {"id": str(h.id), "day_of_week": h.day_of_week, "start_time": h.start_time.isoformat(), "end_time": h.end_time.isoformat()}
        for h in hours
    ]


async def _tool_add_working_hours(db, ctx, organization_id, day_of_week, start_time, end_time):
    _, staff_id = await _own_staff_id_in_org(db, ctx, organization_id)
    await schedule_service.enforce_daily_edit_limit(db, staff_id)
    wh = await schedule_service.create_working_hours(
        db, staff_id, WorkingHoursCreate(day_of_week=int(day_of_week), start_time=start_time, end_time=end_time)
    )
    return {"id": str(wh.id), "day_of_week": wh.day_of_week, "start_time": wh.start_time.isoformat(), "end_time": wh.end_time.isoformat()}


async def _tool_delete_working_hours(db, ctx, organization_id, working_hours_id):
    _, staff_id = await _own_staff_id_in_org(db, ctx, organization_id)
    await schedule_service.enforce_daily_edit_limit(db, staff_id)
    await schedule_service.delete_working_hours(db, staff_id, uuid.UUID(working_hours_id))
    return {"deleted": True}


# -- owner/admin --


async def _tool_get_staff_overview(db, ctx, organization_id):
    await _require_org_role(db, ctx, organization_id, (MembershipRole.OWNER, MembershipRole.ADMIN))
    org_uuid = uuid.UUID(organization_id)
    pairs = await staff_service.list_staff(db, org_uuid)
    today = date_type.today()
    out = []
    for s, u in pairs:
        bookings = await booking_service.list_bookings_for_org(db, org_uuid, s.id)
        today_bookings = [
            b for b in bookings if b.start_time.date() == today and b.status in (BookingStatus.CONFIRMED, BookingStatus.PENDING)
        ]
        client_ids = list({b.client_id for b in today_bookings})
        clients = []
        if client_ids:
            names = await db.execute(select(User.full_name).where(User.id.in_(client_ids)))
            clients = [row[0] for row in names.all()]
        out.append(
            {
                "staff_id": str(s.id),
                "membership_id": str(s.membership_id),
                "full_name": u.full_name,
                "title": s.title,
                "bookings_today": len(today_bookings),
                "todays_clients": clients,
            }
        )
    return out


async def _tool_list_pending_staff_applications(db, ctx, organization_id):
    await _require_org_role(db, ctx, organization_id, (MembershipRole.OWNER, MembershipRole.ADMIN))
    apps = await application_service.list_staff_applications_for_org(db, uuid.UUID(organization_id))
    return [
        {"application_id": str(a.id), "desired_title": a.desired_title, "experience": a.experience, "has_cv": bool(a.cv_url)}
        for a in apps
    ]


async def _tool_review_staff_cv(db, ctx, application_id):
    application = await db.get(StaffApplication, uuid.UUID(application_id))
    if application is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application not found")
    await _require_org_role(db, ctx, str(application.organization_id), (MembershipRole.OWNER, MembershipRole.ADMIN))
    return {
        "desired_title": application.desired_title,
        "experience": application.experience,
        "cv_text": _extract_cv_text(application.cv_url),
    }


async def _tool_soft_delete_staff(db, ctx, membership_id):
    target = await db.get(OrganizationMembership, uuid.UUID(membership_id))
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Member not found")
    membership = await _require_org_role(db, ctx, str(target.organization_id), (MembershipRole.OWNER, MembershipRole.ADMIN))
    await member_service.remove_member(db, target.organization_id, target.id, membership)
    return {"removed": True}


# -- platform admin --


async def _tool_get_platform_overview(db, ctx):
    _require_platform_admin_ctx(ctx)
    return await platform_service.get_platform_stats(db)


async def _tool_search_users(db, ctx, query):
    _require_platform_admin_ctx(ctx)
    # include_deleted=True — a user worth restoring is, by definition,
    # already deactivated, so excluding them here made restore_user
    # permanently unable to find anyone to act on.
    users = await platform_service.list_users(db, include_deleted=True, q=query)
    return [
        {
            "user_id": str(u.id),
            "full_name": u.full_name,
            "email": u.email,
            "status": "deactivated" if u.deleted_at is not None else "active",
        }
        for u in users[:10]
    ]


async def _tool_list_pending_business_applications(db, ctx):
    _require_platform_admin_ctx(ctx)
    apps = await application_service.list_pending_business_applications(db)
    return [
        {"application_id": str(a.id), "business_name": a.business_name, "business_type": a.business_type, "has_cv": bool(a.cv_url)}
        for a in apps
    ]


async def _tool_review_business_cv(db, ctx, application_id):
    _require_platform_admin_ctx(ctx)
    application = await db.get(BusinessApplication, uuid.UUID(application_id))
    if application is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application not found")
    return {
        "business_name": application.business_name,
        "business_type": application.business_type,
        "experience": application.experience,
        "cv_text": _extract_cv_text(application.cv_url),
    }


async def _tool_approve_business_application(db, ctx, application_id):
    _require_platform_admin_ctx(ctx)
    app = await application_service.approve_business_application(db, uuid.UUID(application_id), ctx.user)
    return {"approved": True, "created_organization_id": str(app.created_organization_id) if app.created_organization_id else None}


async def _tool_reject_business_application(db, ctx, application_id, reason):
    _require_platform_admin_ctx(ctx)
    await application_service.reject_business_application(db, uuid.UUID(application_id), ctx.user, reason)
    return {"rejected": True}


async def _tool_soft_delete_user(db, ctx, user_id):
    _require_platform_admin_ctx(ctx)
    user = await platform_service.soft_delete_user(db, ctx.user, uuid.UUID(user_id))
    return {"deactivated": True, "user_id": str(user.id)}


async def _tool_restore_user(db, ctx, user_id):
    _require_platform_admin_ctx(ctx)
    user = await platform_service.restore_user(db, uuid.UUID(user_id))
    return {"restored": True, "user_id": str(user.id)}


_DISPATCH = {
    "find_top_businesses": _tool_find_top_businesses,
    "search_businesses": _tool_search_businesses,
    "find_top_staff": _tool_find_top_staff,
    "list_services": _tool_list_services,
    "check_availability": _tool_check_availability,
    "create_booking": _tool_create_booking,
    "list_my_bookings": _tool_list_my_bookings,
    "cancel_booking": _tool_cancel_booking,
    "open_business_chat": _tool_open_business_chat,
    "open_support_chat": _tool_open_support_chat,
    "list_my_working_hours": _tool_list_my_working_hours,
    "add_working_hours": _tool_add_working_hours,
    "delete_working_hours": _tool_delete_working_hours,
    "get_staff_overview": _tool_get_staff_overview,
    "list_pending_staff_applications": _tool_list_pending_staff_applications,
    "review_staff_cv": _tool_review_staff_cv,
    "soft_delete_staff": _tool_soft_delete_staff,
    "get_platform_overview": _tool_get_platform_overview,
    "search_users": _tool_search_users,
    "list_pending_business_applications": _tool_list_pending_business_applications,
    "review_business_cv": _tool_review_business_cv,
    "approve_business_application": _tool_approve_business_application,
    "reject_business_application": _tool_reject_business_application,
    "soft_delete_user": _tool_soft_delete_user,
    "restore_user": _tool_restore_user,
}


async def _dispatch_tool(db: AsyncSession, ctx: RoleContext, name: str, arguments: dict):
    handler = _DISPATCH.get(name)
    if handler is None:
        raise ValueError(f"Unknown tool: {name}")
    return await handler(db, ctx, **arguments)


# --------------------------------------------------------------- rate limit --


async def _enforce_daily_message_limit(db: AsyncSession, user: User, ctx: "RoleContext") -> bool:
    """Returns True if the message is allowed (and counts it), False if the
    caller has hit today's limit. The platform admin ("owner of the web")
    and org-level admins never hit this — the daily cap exists for the
    free-tier client/staff/business-owner personas, not the people running
    the place."""
    if user.is_platform_admin or any(o["role"] == "admin" for o in ctx.orgs):
        return True
    today = date_type.today()
    if user.ai_message_date != today:
        user.ai_message_date = today
        user.ai_message_count = 0
    if user.ai_message_count >= MAX_DAILY_AI_MESSAGES:
        return False
    user.ai_message_count += 1
    await db.commit()
    return True


# ------------------------------------------------------------------ history --


async def get_history(db: AsyncSession, user_id: uuid.UUID, limit: int = 100) -> list[AiMessage]:
    result = await db.execute(
        select(AiMessage).where(AiMessage.user_id == user_id).order_by(AiMessage.created_at.desc()).limit(limit)
    )
    rows = list(result.scalars().all())
    rows.reverse()
    return rows


async def _recent_context(db: AsyncSession, user_id: uuid.UUID, limit: int = 20) -> list[dict]:
    rows = await get_history(db, user_id, limit)
    return [{"role": m.role, "content": m.content} for m in rows]


async def _save_turn(db: AsyncSession, user_id: uuid.UUID, role: str, content: str) -> AiMessage:
    message = AiMessage(user_id=user_id, role=role, content=content[:4000])
    db.add(message)
    await db.commit()
    await db.refresh(message)
    return message


# --------------------------------------------------------------------- chat --


def _provider_api_key(provider: str) -> str | None:
    return settings.groq_api_key if provider == "groq" else settings.deepseek_api_key


def _client_for(provider: str) -> AsyncOpenAI:
    api_key = _provider_api_key(provider)
    if not api_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=f"AI assistant ({provider}) is not configured"
        )
    return AsyncOpenAI(api_key=api_key, base_url=PROVIDERS[provider]["base_url"])


async def chat(db: AsyncSession, user: User, message: str, background_tasks: BackgroundTasks) -> AiMessage:
    """The single entrypoint — resolves the caller's real roles, enforces
    the daily limit, runs the tool-calling loop, and persists both sides of
    the conversation. Returns the saved assistant AiMessage row."""
    ctx = await _resolve_role_context(db, user, background_tasks)

    if not await _enforce_daily_message_limit(db, user, ctx):
        await _save_turn(db, user.id, "user", message)
        return await _save_turn(db, user.id, "assistant", LIMIT_REACHED_MESSAGE)

    await _save_turn(db, user.id, "user", message)
    provider = await get_active_provider(db)
    provider_config = PROVIDERS[provider]
    ai_client = _client_for(provider)
    system_prompt = _build_system_prompt(ctx)
    tools = _tools_for(ctx)

    messages: list[dict] = [{"role": "system", "content": system_prompt}]
    messages += await _recent_context(db, user.id, limit=20)

    reply_text = "Sorry, I had trouble completing that — could you try again?"
    for _ in range(MAX_TOOL_ROUNDTRIPS):
        try:
            extra_kwargs = {}
            if provider_config["reasoning_effort"]:
                # Low temperature — this assistant is taking real actions (bookings,
                # deletions), not writing creatively; verified live against "low"
                # reasoning_effort too, which chains multiple tool calls unreliably
                # (asks the client for a raw staff UUID instead of looking it up
                # itself) — "medium" is the floor that still reasons correctly.
                # DeepSeek's API doesn't accept this param at all, hence conditional.
                extra_kwargs["reasoning_effort"] = provider_config["reasoning_effort"]
            response = await ai_client.chat.completions.create(
                model=provider_config["model"],
                messages=messages,
                tools=tools,
                tool_choice="auto",
                temperature=0.2,
                **extra_kwargs,
            )
        except Exception:  # noqa: BLE001 — a malformed tool call, a transient provider error, an
            # encoding hiccup logging a Unicode reply, whatever — the user gets a plain apology
            # instead of a 500, and can just retry.
            break
        choice = response.choices[0].message

        if not choice.tool_calls:
            reply_text = choice.content or reply_text
            break

        messages.append({"role": "assistant", "content": choice.content, "tool_calls": [tc.model_dump() for tc in choice.tool_calls]})

        for call in choice.tool_calls:
            try:
                arguments = json.loads(call.function.arguments or "{}")
                result = await _dispatch_tool(db, ctx, call.function.name, arguments)
            except HTTPException as exc:
                result = {"error": exc.detail}
            except Exception as exc:  # noqa: BLE001 — surfaced to the model as a tool error, not a crash
                result = {"error": str(exc)}
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call.id,
                    "content": json.dumps(result, default=_json_default),
                }
            )
    else:
        reply_text = "Sorry, I had trouble completing that — could you try again?"

    return await _save_turn(db, user.id, "assistant", reply_text)


async def transcribe_audio(audio_bytes: bytes, filename: str, language: str | None = None) -> str:
    """Voice input, transcribed to real text — not stored/sent as an audio
    clip. Whisper only exists on Groq's side of this integration (DeepSeek
    doesn't host a transcription model), so this always uses the Groq key
    regardless of which provider is active for chat.

    `language` is an ISO-639-1 hint (the caller's current UI locale) —
    without it, Whisper auto-detects from the audio alone and a short or
    noisy clip can get misidentified as some other language entirely,
    producing fluent-looking gibberish in the wrong alphabet instead of an
    error. If the hint itself is rejected (not every locale this app
    supports is necessarily one Whisper recognizes), retried once without
    it rather than failing the whole request over a hint that didn't help."""
    if not settings.groq_api_key:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Voice transcription is not configured")
    client = AsyncOpenAI(api_key=settings.groq_api_key, base_url=PROVIDERS["groq"]["base_url"])

    async def _call(lang: str | None):
        kwargs = {"language": lang} if lang else {}
        return await client.audio.transcriptions.create(
            model=TRANSCRIBE_MODEL, file=(filename, audio_bytes), response_format="text", **kwargs
        )

    try:
        transcript = await _call(language)
    except Exception:  # noqa: BLE001 — an unsupported/invalid language hint, retry plain
        if not language:
            raise
        transcript = await _call(None)
    # response_format="text" returns a bare string on some SDK paths and a
    # small object with it elsewhere depending on transport — handle both.
    return transcript if isinstance(transcript, str) else str(transcript)
