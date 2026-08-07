from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, Request, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import get_current_user, require_platform_admin
from app.core.rate_limit import limiter
from app.models.user import User
from app.schemas.ai import (
    AiChatRequest,
    AiChatResponse,
    AiMessageOut,
    AiProviderOut,
    AiProviderUpdate,
    AiTranscriptionOut,
)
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


@router.get("/provider", response_model=AiProviderOut)
async def get_provider(current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return AiProviderOut(provider=await ai_service.get_active_provider(db))


@router.patch("/provider", response_model=AiProviderOut)
async def set_provider(
    data: AiProviderUpdate,
    _admin: User = Depends(require_platform_admin),
    db: AsyncSession = Depends(get_db),
):
    provider = await ai_service.set_active_provider(db, data.provider)
    return AiProviderOut(provider=provider)


@router.post("/transcribe", response_model=AiTranscriptionOut)
@limiter.limit("30/hour")
async def transcribe(
    request: Request,
    file: UploadFile = File(...),
    language: str | None = Form(default=None),
    current_user: User = Depends(get_current_user),
):
    audio_bytes = await file.read()
    text = await ai_service.transcribe_audio(audio_bytes, file.filename or "voice.webm", language)
    return AiTranscriptionOut(text=text)
