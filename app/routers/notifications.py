import uuid

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import AsyncSessionLocal, get_db
from app.core.dependencies import get_current_user
from app.core.security import decode_token
from app.core.ws_manager import user_connections
from app.models.user import User
from app.schemas.user_notification import NotificationListOut
from app.services import notification_hub

router = APIRouter(tags=["notifications"])


@router.get("/notifications", response_model=NotificationListOut)
async def list_notifications(
    current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    notifications = await notification_hub.list_for_user(db, current_user.id)
    unread = await notification_hub.unread_count(db, current_user.id)
    return NotificationListOut(unread_count=unread, notifications=notifications)


@router.post("/notifications/{notification_id}/read", status_code=status.HTTP_204_NO_CONTENT)
async def mark_notification_read(
    notification_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await notification_hub.mark_read(db, current_user.id, notification_id)


@router.post("/notifications/read-all", status_code=status.HTTP_204_NO_CONTENT)
async def mark_all_notifications_read(
    current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    await notification_hub.mark_all_read(db, current_user.id)


@router.websocket("/ws/notifications")
async def notifications_websocket(websocket: WebSocket):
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

    user_id = uuid.UUID(payload["sub"])
    async with AsyncSessionLocal() as db:
        user = await db.get(User, user_id)
        if user is None or not user.is_active:
            await websocket.close(code=4401)
            return

    await user_connections.connect(user_id, websocket)
    try:
        while True:
            # This socket is push-only from the server's side — the client
            # never sends anything meaningful, but we still need to consume
            # frames (including the close handshake) to detect disconnects.
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        user_connections.disconnect(user_id, websocket)
