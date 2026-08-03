"""In-app notification-bell delivery — distinct from notification_service.py,
which sends emails. This creates the DB row a user sees in their bell and
pushes it live over their notification WebSocket if they're connected."""

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import AsyncSessionLocal
from app.core.ws_manager import user_connections
from app.models.enums import NotificationKind
from app.models.user_notification import UserNotification
from app.schemas.user_notification import UserNotificationOut


async def push(
    db: AsyncSession,
    user_id: uuid.UUID,
    kind: NotificationKind,
    title: str,
    body: str | None = None,
    link: str | None = None,
    *,
    title_key: str | None = None,
    body_key: str | None = None,
    params: dict[str, Any] | None = None,
) -> UserNotificationOut:
    notification = UserNotification(
        user_id=user_id,
        kind=kind,
        title=title,
        body=body,
        title_key=title_key,
        body_key=body_key,
        params=params,
        link=link,
    )
    db.add(notification)
    await db.commit()
    await db.refresh(notification)
    out = UserNotificationOut.model_validate(notification)
    await user_connections.send_to_user(user_id, {"type": "notification", "notification": out.model_dump(mode="json")})
    return out


async def push_standalone(
    user_id: uuid.UUID,
    kind: NotificationKind,
    title: str,
    body: str | None = None,
    link: str | None = None,
    *,
    title_key: str | None = None,
    body_key: str | None = None,
    params: dict[str, Any] | None = None,
) -> None:
    """Same as push(), but opens its own session — for call sites (background
    tasks, webhooks) that don't already have a request-scoped `db`."""
    async with AsyncSessionLocal() as db:
        await push(db, user_id, kind, title, body, link, title_key=title_key, body_key=body_key, params=params)


async def list_for_user(db: AsyncSession, user_id: uuid.UUID, limit: int = 30) -> list[UserNotificationOut]:
    result = await db.execute(
        select(UserNotification)
        .where(UserNotification.user_id == user_id)
        .order_by(UserNotification.created_at.desc())
        .limit(limit)
    )
    return [UserNotificationOut.model_validate(n) for n in result.scalars().all()]


async def unread_count(db: AsyncSession, user_id: uuid.UUID) -> int:
    result = await db.execute(
        select(func.count()).where(UserNotification.user_id == user_id, UserNotification.read_at.is_(None))
    )
    return result.scalar_one()


async def mark_read(db: AsyncSession, user_id: uuid.UUID, notification_id: uuid.UUID) -> None:
    notification = await db.get(UserNotification, notification_id)
    if notification is None or notification.user_id != user_id:
        return
    if notification.read_at is None:
        notification.read_at = datetime.now(timezone.utc)
        await db.commit()


async def mark_all_read(db: AsyncSession, user_id: uuid.UUID) -> None:
    result = await db.execute(
        select(UserNotification).where(UserNotification.user_id == user_id, UserNotification.read_at.is_(None))
    )
    now = datetime.now(timezone.utc)
    for notification in result.scalars():
        notification.read_at = now
    await db.commit()
