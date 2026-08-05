from fastapi import APIRouter, BackgroundTasks, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.core.rate_limit import limiter
from app.models.user import User
from app.schemas.ai import AiChatRequest, AiChatResponse, AiMessageOut
from app.services import ai_service

# Platform-wide, not org-scoped — the assistant itself resolves which
# business(es) a request is about, since one person can be a client of
# several businesses and staff/owner at others, all at once.
router = APIRouter(prefix="/ai", tags=["ai"])


@router.get("/history", response_model=list[AiMessageOut])
async def get_history(current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await ai_service.get_history(db, current_user.id)


@router.post("/chat", response_model=AiChatResponse)
@limiter.limit("30/hour")
async def chat(
    request: Request,
    data: AiChatRequest,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    reply = await ai_service.chat(db, current_user, data.message, background_tasks)
    return AiChatResponse(reply=reply)
