import uuid

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.models.user import User
from app.schemas.review import ReviewCreate, ReviewListOut, ReviewOut
from app.services import review_service

router = APIRouter(prefix="/reviews", tags=["reviews"])


@router.post("", response_model=ReviewOut, status_code=status.HTTP_201_CREATED)
async def create_review(
    data: ReviewCreate, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    return await review_service.create_review(db, current_user, data)


@router.get("/staff/{staff_id}", response_model=ReviewListOut)
async def staff_reviews(staff_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    return await review_service.list_reviews_for_staff(db, staff_id)


@router.get("/organization/{organization_id}", response_model=ReviewListOut)
async def organization_reviews(organization_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    return await review_service.list_reviews_for_organization(db, organization_id)
