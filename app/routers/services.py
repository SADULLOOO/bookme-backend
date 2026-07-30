import uuid
from typing import List

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import get_membership, require_role
from app.models.enums import MembershipRole
from app.models.membership import OrganizationMembership
from app.schemas.service import (
    ServiceCategoryCreate,
    ServiceCategoryOut,
    ServiceCreate,
    ServiceOut,
    ServiceUpdate,
)
from app.services import catalog_service

router = APIRouter(prefix="/organizations/{organization_id}", tags=["services"])


@router.post("/service-categories", response_model=ServiceCategoryOut, status_code=status.HTTP_201_CREATED)
async def create_service_category(
    organization_id: uuid.UUID,
    data: ServiceCategoryCreate,
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(require_role(MembershipRole.OWNER, MembershipRole.ADMIN)),
):
    return await catalog_service.create_category(db, organization_id, data)


@router.get("/service-categories", response_model=List[ServiceCategoryOut])
async def list_service_categories(
    organization_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(get_membership),
):
    return await catalog_service.list_categories(db, organization_id)


@router.delete("/service-categories/{category_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_service_category(
    organization_id: uuid.UUID,
    category_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(require_role(MembershipRole.OWNER, MembershipRole.ADMIN)),
):
    await catalog_service.delete_category(db, organization_id, category_id)


@router.post("/services", response_model=ServiceOut, status_code=status.HTTP_201_CREATED)
async def create_service(
    organization_id: uuid.UUID,
    data: ServiceCreate,
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(require_role(MembershipRole.OWNER, MembershipRole.ADMIN)),
):
    return await catalog_service.create_service(db, organization_id, data)


@router.get("/services", response_model=List[ServiceOut])
async def list_services(
    organization_id: uuid.UUID,
    branch_id: uuid.UUID | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(get_membership),
):
    return await catalog_service.list_services(db, organization_id, branch_id)


@router.get("/services/{service_id}", response_model=ServiceOut)
async def get_service(
    organization_id: uuid.UUID,
    service_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(get_membership),
):
    return await catalog_service.get_service_or_404(db, organization_id, service_id)


@router.patch("/services/{service_id}", response_model=ServiceOut)
async def update_service(
    organization_id: uuid.UUID,
    service_id: uuid.UUID,
    data: ServiceUpdate,
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(require_role(MembershipRole.OWNER, MembershipRole.ADMIN)),
):
    return await catalog_service.update_service(db, organization_id, service_id, data)


@router.delete("/services/{service_id}", status_code=status.HTTP_204_NO_CONTENT)
async def deactivate_service(
    organization_id: uuid.UUID,
    service_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(require_role(MembershipRole.OWNER, MembershipRole.ADMIN)),
):
    await catalog_service.deactivate_service(db, organization_id, service_id)
