import uuid

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import get_current_user, get_or_create_client_membership
from app.core.rate_limit import limiter
from app.models.membership import OrganizationMembership
from app.models.user import User
from app.schemas.ai import AiChatRequest, AiChatResponse
from app.services import ai_service

router = APIRouter(prefix="/organizations/{organization_id}/ai", tags=["ai"])


@router.post("/chat", response_model=AiChatResponse)
@limiter.limit("20/hour")
async def chat(
    request: Request,
    organization_id: uuid.UUID,
    data: AiChatRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(get_or_create_client_membership),
):
    reply, booking = await ai_service.chat(
        db, organization_id, current_user, data.message, [h.model_dump() for h in data.history]
    )
    return AiChatResponse(reply=reply, booking=booking)
