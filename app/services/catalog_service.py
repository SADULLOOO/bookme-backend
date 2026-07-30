import uuid

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.branch import Branch
from app.models.service import Service, ServiceCategory
from app.schemas.service import ServiceCategoryCreate, ServiceCreate, ServiceUpdate


async def _validate_branch_in_org(db: AsyncSession, organization_id: uuid.UUID, branch_id: uuid.UUID) -> None:
    result = await db.execute(select(Branch.id).where(Branch.id == branch_id, Branch.organization_id == organization_id))
    if result.scalar_one_or_none() is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Branch does not belong to this organization")


async def create_category(db: AsyncSession, organization_id: uuid.UUID, data: ServiceCategoryCreate) -> ServiceCategory:
    category = ServiceCategory(organization_id=organization_id, name=data.name)
    db.add(category)
    await db.commit()
    await db.refresh(category)
    return category


async def list_categories(db: AsyncSession, organization_id: uuid.UUID) -> list[ServiceCategory]:
    result = await db.execute(select(ServiceCategory).where(ServiceCategory.organization_id == organization_id))
    return list(result.scalars().all())


async def get_category_or_404(db: AsyncSession, organization_id: uuid.UUID, category_id: uuid.UUID) -> ServiceCategory:
    result = await db.execute(
        select(ServiceCategory).where(
            ServiceCategory.id == category_id, ServiceCategory.organization_id == organization_id
        )
    )
    category = result.scalar_one_or_none()
    if category is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Service category not found")
    return category


async def delete_category(db: AsyncSession, organization_id: uuid.UUID, category_id: uuid.UUID) -> None:
    category = await get_category_or_404(db, organization_id, category_id)
    await db.delete(category)
    await db.commit()


async def create_service(db: AsyncSession, organization_id: uuid.UUID, data: ServiceCreate) -> Service:
    if data.branch_id is not None:
        await _validate_branch_in_org(db, organization_id, data.branch_id)
    if data.category_id is not None:
        await get_category_or_404(db, organization_id, data.category_id)

    service = Service(organization_id=organization_id, **data.model_dump())
    db.add(service)
    await db.commit()
    await db.refresh(service)
    return service


async def list_services(
    db: AsyncSession, organization_id: uuid.UUID, branch_id: uuid.UUID | None = None
) -> list[Service]:
    stmt = select(Service).where(Service.organization_id == organization_id)
    if branch_id is not None:
        stmt = stmt.where(Service.branch_id == branch_id)
    result = await db.execute(stmt)
    return list(result.scalars().all())


async def get_service_or_404(db: AsyncSession, organization_id: uuid.UUID, service_id: uuid.UUID) -> Service:
    result = await db.execute(select(Service).where(Service.id == service_id, Service.organization_id == organization_id))
    service = result.scalar_one_or_none()
    if service is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Service not found")
    return service


async def update_service(
    db: AsyncSession, organization_id: uuid.UUID, service_id: uuid.UUID, data: ServiceUpdate
) -> Service:
    service = await get_service_or_404(db, organization_id, service_id)
    updates = data.model_dump(exclude_unset=True)
    if updates.get("branch_id") is not None:
        await _validate_branch_in_org(db, organization_id, updates["branch_id"])
    if updates.get("category_id") is not None:
        await get_category_or_404(db, organization_id, updates["category_id"])
    for field, value in updates.items():
        setattr(service, field, value)
    await db.commit()
    await db.refresh(service)
    return service


async def deactivate_service(db: AsyncSession, organization_id: uuid.UUID, service_id: uuid.UUID) -> None:
    service = await get_service_or_404(db, organization_id, service_id)
    service.is_active = False
    await db.commit()
