import uuid

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.branch import Branch
from app.models.organization import Organization
from app.schemas.branch import BranchCreate, BranchUpdate


async def create_branch(db: AsyncSession, organization: Organization, data: BranchCreate) -> Branch:
    branch = Branch(
        organization_id=organization.id,
        name=data.name,
        address=data.address,
        timezone=data.timezone or organization.timezone,
        phone=data.phone,
    )
    db.add(branch)
    await db.commit()
    await db.refresh(branch)
    return branch


async def list_branches(db: AsyncSession, organization_id: uuid.UUID) -> list[Branch]:
    result = await db.execute(select(Branch).where(Branch.organization_id == organization_id))
    return list(result.scalars().all())


async def get_branch_or_404(db: AsyncSession, organization_id: uuid.UUID, branch_id: uuid.UUID) -> Branch:
    result = await db.execute(select(Branch).where(Branch.id == branch_id, Branch.organization_id == organization_id))
    branch = result.scalar_one_or_none()
    if branch is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Branch not found")
    return branch


async def update_branch(
    db: AsyncSession, organization_id: uuid.UUID, branch_id: uuid.UUID, data: BranchUpdate
) -> Branch:
    branch = await get_branch_or_404(db, organization_id, branch_id)
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(branch, field, value)
    await db.commit()
    await db.refresh(branch)
    return branch


async def deactivate_branch(db: AsyncSession, organization_id: uuid.UUID, branch_id: uuid.UUID) -> None:
    branch = await get_branch_or_404(db, organization_id, branch_id)
    branch.is_active = False
    await db.commit()
