import uuid

from fastapi import APIRouter, Depends, Query, WebSocket, WebSocketDisconnect, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import AsyncSessionLocal, get_db
from app.core.dependencies import get_current_user, require_platform_admin, require_role
from app.core.security import decode_token
from app.core.ws_manager import chat_connections
from app.models.chat import ChatConversation
from app.models.enums import MembershipRole
from app.models.membership import OrganizationMembership
from app.models.organization import Organization
from app.models.user import User
from app.schemas.chat import (
    ChatConversationCreate,
    ChatConversationOut,
    ChatMessageCreate,
    ChatMessageListOut,
    ChatMessageOut,
)
from app.services import chat_service, staff_service

router = APIRouter(tags=["chat"])


@router.post("/chat/conversations", response_model=ChatConversationOut, status_code=status.HTTP_201_CREATED)
async def start_conversation(
    data: ChatConversationCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    conversation = await chat_service.get_or_create_conversation(db, current_user, data.organization_id)
    conversations = await chat_service.list_conversations_for_client(db, current_user)
    return next(c for c in conversations if c.id == conversation.id)


@router.get("/chat/conversations", response_model=list[ChatConversationOut])
async def my_conversations(
    current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    return await chat_service.list_conversations_for_client(db, current_user)


@router.post("/chat/support", response_model=ChatConversationOut, status_code=status.HTTP_201_CREATED)
async def start_support_conversation(
    current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    conversation = await chat_service.get_or_create_platform_support_conversation(db, current_user)
    conversations = await chat_service.list_conversations_for_client(db, current_user)
    return next(c for c in conversations if c.id == conversation.id)


@router.get("/chat/support/conversations", response_model=list[ChatConversationOut])
async def support_inbox(
    current_user: User = Depends(require_platform_admin), db: AsyncSession = Depends(get_db)
):
    return await chat_service.list_platform_support_conversations(db)


@router.get(
    "/organizations/{organization_id}/chat/conversations",
    response_model=list[ChatConversationOut],
)
async def organization_inbox(
    organization_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(
        require_role(MembershipRole.OWNER, MembershipRole.ADMIN, MembershipRole.STAFF)
    ),
):
    staff_id = None
    if membership.role == MembershipRole.STAFF:
        staff_id = await staff_service.get_own_staff_id(db, membership)
        if staff_id is None:
            return []
    return await chat_service.list_conversations_for_organization(db, organization_id, staff_id)


@router.get("/chat/conversations/{conversation_id}/messages", response_model=ChatMessageListOut)
async def get_messages(
    conversation_id: uuid.UUID,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    conversation = await chat_service.get_conversation_or_404(db, conversation_id)
    await chat_service.require_access(db, current_user, conversation)
    messages = await chat_service.list_messages(db, conversation_id, limit, offset)

    # Explicit lookups, not `conversation.organization` / `.client` — those
    # are lazy-loaded relationships, and this session is async: touching a
    # not-yet-loaded relationship outside an awaited load blows up with
    # "MissingGreenlet" instead of quietly lazy-loading like sync SQLAlchemy.
    organization = await db.get(Organization, conversation.organization_id) if conversation.organization_id else None
    client = await db.get(User, conversation.client_id)
    conversation_out = ChatConversationOut(
        id=conversation.id,
        organization_id=conversation.organization_id,
        organization_name=organization.name if organization else chat_service.SUPPORT_THREAD_NAME,
        client_id=client.id,
        client_name=client.full_name,
        last_message_at=conversation.last_message_at,
        last_message_preview=messages[-1].body if messages else None,
        unread_count=0,
    )
    return ChatMessageListOut(conversation=conversation_out, messages=messages)


@router.post("/chat/conversations/{conversation_id}/messages", response_model=ChatMessageOut, status_code=status.HTTP_201_CREATED)
async def send_message(
    conversation_id: uuid.UUID,
    data: ChatMessageCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    conversation = await chat_service.get_conversation_or_404(db, conversation_id)
    role = await chat_service.require_access(db, current_user, conversation)
    message = await chat_service.create_message(db, conversation, current_user, role, data.body)
    await chat_connections.broadcast(
        conversation_id, {"type": "message", "message": message.model_dump(mode="json")}
    )
    await chat_service.notify_new_message(db, conversation, message)
    return message


@router.post("/chat/conversations/{conversation_id}/read", status_code=status.HTTP_204_NO_CONTENT)
async def mark_conversation_read(
    conversation_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    conversation = await chat_service.get_conversation_or_404(db, conversation_id)
    role = await chat_service.require_access(db, current_user, conversation)
    read_at = await chat_service.mark_read(db, conversation, role)
    if read_at is not None:
        await chat_connections.broadcast(
            conversation_id,
            {
                "type": "read",
                "conversation_id": str(conversation_id),
                "reader_role": role.value,
                "read_at": read_at.isoformat(),
            },
        )


@router.websocket("/ws/chat/{conversation_id}")
async def chat_websocket(websocket: WebSocket, conversation_id: uuid.UUID):
    token = websocket.query_params.get("token")
    if not token:
        await websocket.close(code=4401)
        return
    try:
        payload = decode_token(token)
    except ValueError:
        await websocket.close(code=4401)
        return
    if payload.get("type") != "access":
        await websocket.close(code=4401)
        return

    async with AsyncSessionLocal() as db:
        user = await db.get(User, uuid.UUID(payload["sub"]))
        if user is None or not user.is_active:
            await websocket.close(code=4401)
            return

        conversation = await db.get(ChatConversation, conversation_id)
        if conversation is None:
            await websocket.close(code=4404)
            return

        role = await chat_service.resolve_access(db, user, conversation)
        if role is None:
            await websocket.close(code=4403)
            return

    await chat_connections.connect(conversation_id, websocket)
    try:
        while True:
            data = await websocket.receive_json()
            body = (data or {}).get("body", "").strip()
            if not body:
                continue
            async with AsyncSessionLocal() as db:
                conversation = await chat_service.get_conversation_or_404(db, conversation_id)
                message = await chat_service.create_message(db, conversation, user, role, body)
                await chat_connections.broadcast(
                    conversation_id, {"type": "message", "message": message.model_dump(mode="json")}
                )
                await chat_service.notify_new_message(db, conversation, message)
    except WebSocketDisconnect:
        pass
    finally:
        chat_connections.disconnect(conversation_id, websocket)
