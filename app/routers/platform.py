import uuid
from typing import List

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import require_platform_admin
from app.models.user import User
from app.schemas.user import PlatformUserOut
from app.services import platform_service

router = APIRouter(prefix="/platform", tags=["platform"])


@router.get("/users", response_model=List[PlatformUserOut])
async def list_platform_users(
    q: str | None = Query(default=None, max_length=100),
    db: AsyncSession = Depends(get_db),
    _admin: User = Depends(require_platform_admin),
):
    return await platform_service.list_users(db, include_deleted=False, q=q)


@router.get("/users/trash", response_model=List[PlatformUserOut])
async def list_trashed_users(
    db: AsyncSession = Depends(get_db),
    _admin: User = Depends(require_platform_admin),
):
    return await platform_service.list_trashed_users(db)


@router.delete("/users/{user_id}", response_model=PlatformUserOut)
async def remove_user(
    user_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_platform_admin),
):
    return await platform_service.soft_delete_user(db, admin, user_id)


@router.post("/users/{user_id}/restore", response_model=PlatformUserOut)
async def restore_user(
    user_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _admin: User = Depends(require_platform_admin),
):
    return await platform_service.restore_user(db, user_id)


@router.delete("/users/{user_id}/permanent", status_code=status.HTTP_204_NO_CONTENT)
async def permanently_delete_user(
    user_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_platform_admin),
):
    await platform_service.permanently_delete_user(db, admin, user_id)


@router.get("/stats")
async def platform_stats(
    db: AsyncSession = Depends(get_db),
    _admin: User = Depends(require_platform_admin),
):
    return await platform_service.get_platform_stats(db)
