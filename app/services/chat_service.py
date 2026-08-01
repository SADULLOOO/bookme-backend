import uuid
from datetime import datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.chat import ChatConversation, ChatMessage
from app.models.enums import MembershipRole
from app.models.membership import OrganizationMembership
from app.models.organization import Organization
from app.models.user import User
from app.schemas.chat import ChatConversationOut, ChatMessageOut

STAFF_ROLES = (MembershipRole.STAFF, MembershipRole.ADMIN, MembershipRole.OWNER)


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
    """The role `user` is acting under in this thread, or None if they can't see it."""
    if user.id == conversation.client_id:
        return MembershipRole.CLIENT

    result = await db.execute(
        select(OrganizationMembership.role).where(
            OrganizationMembership.organization_id == conversation.organization_id,
            OrganizationMembership.user_id == user.id,
            OrganizationMembership.is_active.is_(True),
            OrganizationMembership.role.in_(STAFF_ROLES),
        )
    )
    role = result.scalar_one_or_none()
    return role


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


async def mark_read(db: AsyncSession, conversation: ChatConversation, viewer_role: MembershipRole) -> None:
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
    for message in result.scalars():
        message.read_at = now
    await db.commit()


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
    result = await db.execute(
        select(ChatConversation, Organization)
        .join(Organization, ChatConversation.organization_id == Organization.id)
        .where(ChatConversation.client_id == client.id)
        .order_by(ChatConversation.last_message_at.desc().nulls_last())
    )
    out = []
    for conversation, organization in result.all():
        out.append(
            ChatConversationOut(
                id=conversation.id,
                organization_id=organization.id,
                organization_name=organization.name,
                client_id=client.id,
                client_name=client.full_name,
                last_message_at=conversation.last_message_at,
                last_message_preview=await _last_message_preview(db, conversation.id),
                unread_count=await _unread_count(db, conversation.id, STAFF_ROLES),
            )
        )
    return out


async def list_conversations_for_organization(
    db: AsyncSession, organization_id: uuid.UUID
) -> list[ChatConversationOut]:
    result = await db.execute(
        select(ChatConversation, User)
        .join(User, ChatConversation.client_id == User.id)
        .where(ChatConversation.organization_id == organization_id)
        .order_by(ChatConversation.last_message_at.desc().nulls_last())
    )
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
