import uuid

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.branch import Branch
from app.models.enums import MembershipRole
from app.models.membership import OrganizationMembership
from app.models.service import Service
from app.models.staff import StaffProfile, StaffService
from app.models.user import User
from app.schemas.staff import StaffCreate, StaffServiceAssign, StaffUpdate


async def _validate_branch_in_org(db: AsyncSession, organization_id: uuid.UUID, branch_id: uuid.UUID) -> None:
    result = await db.execute(select(Branch.id).where(Branch.id == branch_id, Branch.organization_id == organization_id))
    if result.scalar_one_or_none() is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Branch does not belong to this organization")


async def get_own_staff_id(db: AsyncSession, membership: OrganizationMembership) -> uuid.UUID | None:
    """Resolves the StaffProfile.id tied to a STAFF-role membership. Not a
    lazy `membership.staff_profile` access — that relationship isn't
    eager-loaded by get_membership() and would raise MissingGreenlet here."""
    return await db.scalar(select(StaffProfile.id).where(StaffProfile.membership_id == membership.id))


async def create_staff(
    db: AsyncSession, organization_id: uuid.UUID, data: StaffCreate
) -> tuple[StaffProfile, User]:
    await _validate_branch_in_org(db, organization_id, data.branch_id)

    result = await db.execute(select(User).where(User.email == data.email))
    user = result.scalar_one_or_none()
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No registered user with this email — they must sign up first",
        )

    result = await db.execute(
        select(OrganizationMembership).where(
            OrganizationMembership.user_id == user.id,
            OrganizationMembership.organization_id == organization_id,
        )
    )
    membership = result.scalar_one_or_none()
    if membership is None:
        membership = OrganizationMembership(
            user_id=user.id, organization_id=organization_id, role=MembershipRole.STAFF
        )
        db.add(membership)
        await db.flush()

    result = await db.execute(select(StaffProfile).where(StaffProfile.membership_id == membership.id))
    if result.scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="This user is already staff at this organization"
        )

    staff = StaffProfile(
        membership_id=membership.id,
        branch_id=data.branch_id,
        title=data.title,
        bio=data.bio,
        avatar_url=data.avatar_url,
        calendar_color=data.calendar_color,
    )
    db.add(staff)
    await db.commit()
    await db.refresh(staff)
    return staff, user


async def list_staff(db: AsyncSession, organization_id: uuid.UUID) -> list[tuple[StaffProfile, User]]:
    result = await db.execute(
        select(StaffProfile, User)
        .join(OrganizationMembership, StaffProfile.membership_id == OrganizationMembership.id)
        .join(User, OrganizationMembership.user_id == User.id)
        .where(OrganizationMembership.organization_id == organization_id)
    )
    return [(row[0], row[1]) for row in result.all()]


async def get_staff_or_404(
    db: AsyncSession, organization_id: uuid.UUID, staff_id: uuid.UUID
) -> tuple[StaffProfile, User]:
    result = await db.execute(
        select(StaffProfile, User)
        .join(OrganizationMembership, StaffProfile.membership_id == OrganizationMembership.id)
        .join(User, OrganizationMembership.user_id == User.id)
        .where(StaffProfile.id == staff_id, OrganizationMembership.organization_id == organization_id)
    )
    row = result.first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Staff member not found")
    return row[0], row[1]


async def update_staff(
    db: AsyncSession, organization_id: uuid.UUID, staff_id: uuid.UUID, data: StaffUpdate
) -> tuple[StaffProfile, User]:
    staff, user = await get_staff_or_404(db, organization_id, staff_id)
    updates = data.model_dump(exclude_unset=True)
    if updates.get("branch_id") is not None:
        await _validate_branch_in_org(db, organization_id, updates["branch_id"])
    for field, value in updates.items():
        setattr(staff, field, value)
    await db.commit()
    await db.refresh(staff)
    return staff, user


async def remove_staff(db: AsyncSession, organization_id: uuid.UUID, staff_id: uuid.UUID) -> None:
    staff, _ = await get_staff_or_404(db, organization_id, staff_id)
    await db.delete(staff)
    await db.commit()


async def assign_service(
    db: AsyncSession,
    organization_id: uuid.UUID,
    staff_id: uuid.UUID,
    service_id: uuid.UUID,
    data: StaffServiceAssign,
) -> StaffService:
    await get_staff_or_404(db, organization_id, staff_id)

    result = await db.execute(select(Service).where(Service.id == service_id, Service.organization_id == organization_id))
    if result.scalar_one_or_none() is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Service not found")

    result = await db.execute(
        select(StaffService).where(StaffService.staff_id == staff_id, StaffService.service_id == service_id)
    )
    if result.scalar_one_or_none() is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Staff already assigned to this service")

    link = StaffService(
        staff_id=staff_id,
        service_id=service_id,
        price_override=data.price_override,
        duration_override_minutes=data.duration_override_minutes,
    )
    db.add(link)
    await db.commit()
    await db.refresh(link)
    return link


async def list_staff_services(db: AsyncSession, organization_id: uuid.UUID, staff_id: uuid.UUID) -> list[StaffService]:
    await get_staff_or_404(db, organization_id, staff_id)
    result = await db.execute(select(StaffService).where(StaffService.staff_id == staff_id))
    return list(result.scalars().all())


async def unassign_service(db: AsyncSession, organization_id: uuid.UUID, staff_id: uuid.UUID, service_id: uuid.UUID) -> None:
    await get_staff_or_404(db, organization_id, staff_id)
    result = await db.execute(
        select(StaffService).where(StaffService.staff_id == staff_id, StaffService.service_id == service_id)
    )
    link = result.scalar_one_or_none()
    if link is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assignment not found")
    await db.delete(link)
    await db.commit()
