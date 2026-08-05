import uuid
from datetime import datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.booking import Booking
from app.models.chat import ChatConversation, ChatMessage
from app.models.enums import MembershipRole, NotificationKind
from app.models.membership import OrganizationMembership
from app.models.organization import Organization
from app.models.user import User
from app.schemas.chat import ChatConversationOut, ChatMessageOut
from app.services import notification_hub, staff_service

STAFF_ROLES = (MembershipRole.STAFF, MembershipRole.ADMIN, MembershipRole.OWNER)
# Chat notifications go to the people most likely to actually respond — not
# every staff member, who may not own client communication.
NOTIFY_ROLES = (MembershipRole.OWNER, MembershipRole.ADMIN)
SUPPORT_THREAD_NAME = "BookMe Support"


def _to_message_out(message: ChatMessage, sender: User) -> ChatMessageOut:
    return ChatMessageOut(
        id=message.id,
        conversation_id=message.conversation_id,
        sender_id=message.sender_id,
        sender_role=message.sender_role,
        sender_name=sender.full_name,
        body=message.body,
        created_at=message.created_at,
        read_at=message.read_at,
    )


async def get_conversation_or_404(db: AsyncSession, conversation_id: uuid.UUID) -> ChatConversation:
    conversation = await db.get(ChatConversation, conversation_id)
    if conversation is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")
    return conversation


async def resolve_access(db: AsyncSession, user: User, conversation: ChatConversation) -> MembershipRole | None:
    """The role `user` is acting under in this thread, or None if they can't see it.

    OWNER/ADMIN can see every conversation for their organization. A STAFF
    member can only see conversations with clients they've actually served
    (i.e. have a booking with) at that organization — otherwise every staffer
    could read every other staffer's client conversations. A platform-support
    thread (organization_id is None) is visible to the client themself and
    to any platform admin — it isn't scoped to a business at all."""
    if user.id == conversation.client_id:
        return MembershipRole.CLIENT

    if conversation.organization_id is None:
        return MembershipRole.ADMIN if user.is_platform_admin else None

    result = await db.execute(
        select(OrganizationMembership).where(
            OrganizationMembership.organization_id == conversation.organization_id,
            OrganizationMembership.user_id == user.id,
            OrganizationMembership.is_active.is_(True),
            OrganizationMembership.role.in_(STAFF_ROLES),
        )
    )
    membership = result.scalar_one_or_none()
    if membership is None:
        return None
    if membership.role in (MembershipRole.OWNER, MembershipRole.ADMIN):
        return membership.role

    own_staff_id = await staff_service.get_own_staff_id(db, membership)
    if own_staff_id is None:
        return None
    has_relationship = await db.scalar(
        select(Booking.id)
        .where(
            Booking.organization_id == conversation.organization_id,
            Booking.staff_id == own_staff_id,
            Booking.client_id == conversation.client_id,
        )
        .limit(1)
    )
    return membership.role if has_relationship is not None else None


async def require_access(db: AsyncSession, user: User, conversation: ChatConversation) -> MembershipRole:
    role = await resolve_access(db, user, conversation)
    if role is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not a participant in this conversation")
    return role


async def get_or_create_conversation(db: AsyncSession, client: User, organization_id: uuid.UUID) -> ChatConversation:
    organization = await db.get(Organization, organization_id)
    if organization is None or not organization.is_active:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Organization not found")

    result = await db.execute(
        select(ChatConversation).where(
            ChatConversation.organization_id == organization_id, ChatConversation.client_id == client.id
        )
    )
    conversation = result.scalar_one_or_none()
    if conversation is not None:
        return conversation

    conversation = ChatConversation(organization_id=organization_id, client_id=client.id)
    db.add(conversation)
    await db.commit()
    await db.refresh(conversation)
    return conversation


async def get_or_create_platform_support_conversation(db: AsyncSession, client: User) -> ChatConversation:
    result = await db.execute(
        select(ChatConversation).where(
            ChatConversation.organization_id.is_(None), ChatConversation.client_id == client.id
        )
    )
    conversation = result.scalar_one_or_none()
    if conversation is not None:
        return conversation

    conversation = ChatConversation(organization_id=None, client_id=client.id)
    db.add(conversation)
    await db.commit()
    await db.refresh(conversation)
    return conversation


async def create_message(
    db: AsyncSession, conversation: ChatConversation, sender: User, sender_role: MembershipRole, body: str
) -> ChatMessageOut:
    message = ChatMessage(
        conversation_id=conversation.id, sender_id=sender.id, sender_role=sender_role, body=body
    )
    db.add(message)
    conversation.last_message_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(message)
    return _to_message_out(message, sender)


async def notify_new_message(db: AsyncSession, conversation: ChatConversation, message: ChatMessageOut) -> None:
    """Bell notification for the side that didn't send this message — the
    live WebSocket push in the chat UI only reaches someone who has the
    chat page open, this is what reaches them everywhere else."""
    organization = await db.get(Organization, conversation.organization_id) if conversation.organization_id else None
    org_name = organization.name if organization else SUPPORT_THREAD_NAME
    preview = message.body if len(message.body) <= 120 else message.body[:117] + "…"

    if message.sender_role == MembershipRole.CLIENT:
        if conversation.organization_id is None:
            result = await db.execute(
                select(User.id).where(User.is_platform_admin.is_(True), User.deleted_at.is_(None))
            )
        else:
            result = await db.execute(
                select(User.id)
                .join(OrganizationMembership, OrganizationMembership.user_id == User.id)
                .where(
                    OrganizationMembership.organization_id == conversation.organization_id,
                    OrganizationMembership.role.in_(NOTIFY_ROLES),
                    OrganizationMembership.is_active.is_(True),
                )
            )
        for (recipient_id,) in result.all():
            await notification_hub.push(
                db, recipient_id, NotificationKind.NEW_MESSAGE, f"New message — {message.sender_name}", preview,
                link="/app/chat",
                title_key="notif.newMessage.title",
                params={"sender": message.sender_name},
                # Body is the sender's own message text — not app copy, so it
                # isn't run through a translation template, just shown as-is.
            )
    else:
        await notification_hub.push(
            db, conversation.client_id, NotificationKind.NEW_MESSAGE, f"{org_name} replied", preview,
            link="/app/chat",
            title_key="notif.ownerReplied.title",
            params={"org": org_name},
        )


async def list_messages(
    db: AsyncSession, conversation_id: uuid.UUID, limit: int = 50, offset: int = 0
) -> list[ChatMessageOut]:
    result = await db.execute(
        select(ChatMessage, User)
        .join(User, ChatMessage.sender_id == User.id)
        .where(ChatMessage.conversation_id == conversation_id)
        .order_by(ChatMessage.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    rows = list(result.all())
    rows.reverse()
    return [_to_message_out(message, sender) for message, sender in rows]


async def mark_read(db: AsyncSession, conversation: ChatConversation, viewer_role: MembershipRole) -> datetime | None:
    # A client marks staff-side messages read; staff/admin/owner mark the
    # client's messages read. Read state isn't tracked per-individual staffer.
    other_side_is_client = viewer_role != MembershipRole.CLIENT
    stmt = select(ChatMessage).where(
        ChatMessage.conversation_id == conversation.id,
        ChatMessage.read_at.is_(None),
        (ChatMessage.sender_role == MembershipRole.CLIENT)
        if other_side_is_client
        else (ChatMessage.sender_role.in_(STAFF_ROLES)),
    )
    result = await db.execute(stmt)
    now = datetime.now(timezone.utc)
    marked = False
    for message in result.scalars():
        message.read_at = now
        marked = True
    await db.commit()
    return now if marked else None


async def _unread_count(db: AsyncSession, conversation_id: uuid.UUID, from_roles: tuple[MembershipRole, ...]) -> int:
    result = await db.execute(
        select(func.count()).where(
            ChatMessage.conversation_id == conversation_id,
            ChatMessage.read_at.is_(None),
            ChatMessage.sender_role.in_(from_roles),
        )
    )
    return result.scalar_one()


async def _last_message_preview(db: AsyncSession, conversation_id: uuid.UUID) -> str | None:
    result = await db.execute(
        select(ChatMessage.body)
        .where(ChatMessage.conversation_id == conversation_id)
        .order_by(ChatMessage.created_at.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def list_conversations_for_client(db: AsyncSession, client: User) -> list[ChatConversationOut]:
    # outerjoin, not join — a platform-support thread has organization_id
    # None, and an inner join would silently drop it from the client's own
    # conversation list.
    result = await db.execute(
        select(ChatConversation, Organization)
        .outerjoin(Organization, ChatConversation.organization_id == Organization.id)
        .where(ChatConversation.client_id == client.id)
        .order_by(ChatConversation.last_message_at.desc().nulls_last())
    )
    out = []
    for conversation, organization in result.all():
        out.append(
            ChatConversationOut(
                id=conversation.id,
                organization_id=organization.id if organization else None,
                organization_name=organization.name if organization else SUPPORT_THREAD_NAME,
                client_id=client.id,
                client_name=client.full_name,
                last_message_at=conversation.last_message_at,
                last_message_preview=await _last_message_preview(db, conversation.id),
                unread_count=await _unread_count(db, conversation.id, STAFF_ROLES),
            )
        )
    return out


async def list_platform_support_conversations(db: AsyncSession) -> list[ChatConversationOut]:
    result = await db.execute(
        select(ChatConversation, User)
        .join(User, ChatConversation.client_id == User.id)
        .where(ChatConversation.organization_id.is_(None))
        .order_by(ChatConversation.last_message_at.desc().nulls_last())
    )
    out = []
    for conversation, client in result.all():
        out.append(
            ChatConversationOut(
                id=conversation.id,
                organization_id=None,
                organization_name=SUPPORT_THREAD_NAME,
                client_id=client.id,
                client_name=client.full_name,
                last_message_at=conversation.last_message_at,
                last_message_preview=await _last_message_preview(db, conversation.id),
                unread_count=await _unread_count(db, conversation.id, (MembershipRole.CLIENT,)),
            )
        )
    return out


async def list_conversations_for_organization(
    db: AsyncSession, organization_id: uuid.UUID, staff_id: uuid.UUID | None = None
) -> list[ChatConversationOut]:
    """`staff_id` scopes the inbox to conversations with clients that staffer
    has actually booked — pass None for OWNER/ADMIN, who see every
    conversation for the organization."""
    stmt = (
        select(ChatConversation, User)
        .join(User, ChatConversation.client_id == User.id)
        .where(ChatConversation.organization_id == organization_id)
    )
    if staff_id is not None:
        stmt = stmt.where(
            ChatConversation.client_id.in_(
                select(Booking.client_id).where(
                    Booking.organization_id == organization_id, Booking.staff_id == staff_id
                )
            )
        )
    stmt = stmt.order_by(ChatConversation.last_message_at.desc().nulls_last())
    result = await db.execute(stmt)
    organization = await db.get(Organization, organization_id)
    out = []
    for conversation, client in result.all():
        out.append(
            ChatConversationOut(
                id=conversation.id,
                organization_id=organization_id,
                organization_name=organization.name if organization else "",
                client_id=client.id,
                client_name=client.full_name,
                last_message_at=conversation.last_message_at,
                last_message_preview=await _last_message_preview(db, conversation.id),
                unread_count=await _unread_count(db, conversation.id, (MembershipRole.CLIENT,)),
            )
        )
    return out
