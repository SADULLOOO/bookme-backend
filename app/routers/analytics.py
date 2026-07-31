import uuid
from datetime import date, timedelta

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import require_role
from app.models.enums import MembershipRole
from app.models.membership import OrganizationMembership
from app.schemas.analytics import AnalyticsOverview
from app.services import analytics_service

router = APIRouter(prefix="/organizations/{organization_id}/analytics", tags=["analytics"])


@router.get("/overview", response_model=AnalyticsOverview)
async def get_overview(
    organization_id: uuid.UUID,
    from_: date | None = Query(default=None, alias="from"),
    to: date | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(require_role(MembershipRole.OWNER, MembershipRole.ADMIN)),
):
    to_date = to or date.today()
    from_date = from_ or (to_date - timedelta(days=30))
    data = await analytics_service.get_overview(db, organization_id, from_date, to_date)
    return AnalyticsOverview(from_date=from_date, to_date=to_date, **data)
