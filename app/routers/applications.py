import uuid
from typing import List

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import get_current_user, require_platform_admin, require_role
from app.models.application import BusinessApplication, StaffApplication
from app.models.enums import MembershipRole
from app.models.membership import OrganizationMembership
from app.models.organization import Organization
from app.models.user import User
from app.schemas.application import (
    ApplicationReject,
    BusinessApplicationCreate,
    BusinessApplicationOut,
    StaffApplicationCreate,
    StaffApplicationOut,
)
from app.services import application_service

router = APIRouter(tags=["applications"])


async def _staff_out(db: AsyncSession, application: StaffApplication) -> StaffApplicationOut:
    applicant = await db.get(User, application.applicant_id)
    organization = await db.get(Organization, application.organization_id)
    return StaffApplicationOut(
        id=application.id,
        applicant_id=application.applicant_id,
        applicant_name=applicant.full_name if applicant else "",
        organization_id=application.organization_id,
        organization_name=organization.name if organization else "",
        desired_title=application.desired_title,
        cv_url=application.cv_url,
        experience=application.experience,
        status=application.status,
        rejection_reason=application.rejection_reason,
        reviewed_at=application.reviewed_at,
        created_at=application.created_at,
    )


async def _business_out(db: AsyncSession, application: BusinessApplication) -> BusinessApplicationOut:
    applicant = await db.get(User, application.applicant_id)
    return BusinessApplicationOut(
        id=application.id,
        applicant_id=application.applicant_id,
        applicant_name=applicant.full_name if applicant else "",
        business_name=application.business_name,
        business_type=application.business_type,
        contact_phone=application.contact_phone,
        cv_url=application.cv_url,
        experience=application.experience,
        status=application.status,
        rejection_reason=application.rejection_reason,
        created_organization_id=application.created_organization_id,
        reviewed_at=application.reviewed_at,
        created_at=application.created_at,
    )


# --- Staff applications (apply to work at an existing business) -----------


@router.post("/applications/staff", response_model=StaffApplicationOut, status_code=status.HTTP_201_CREATED)
async def submit_staff_application(
    data: StaffApplicationCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    application = await application_service.create_staff_application(db, current_user, data)
    return await _staff_out(db, application)


@router.get("/applications/staff/mine", response_model=List[StaffApplicationOut])
async def my_staff_applications(current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    applications = await application_service.list_my_staff_applications(db, current_user.id)
    return [await _staff_out(db, a) for a in applications]


@router.get(
    "/organizations/{organization_id}/applications/staff",
    response_model=List[StaffApplicationOut],
)
async def org_staff_applications(
    organization_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(require_role(MembershipRole.OWNER, MembershipRole.ADMIN)),
):
    applications = await application_service.list_staff_applications_for_org(db, organization_id)
    return [await _staff_out(db, a) for a in applications]


@router.post(
    "/organizations/{organization_id}/applications/staff/{application_id}/approve",
    response_model=StaffApplicationOut,
)
async def approve_staff_application(
    organization_id: uuid.UUID,
    application_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(require_role(MembershipRole.OWNER, MembershipRole.ADMIN)),
):
    application = await application_service.approve_staff_application(db, organization_id, application_id, current_user)
    return await _staff_out(db, application)


@router.post(
    "/organizations/{organization_id}/applications/staff/{application_id}/reject",
    response_model=StaffApplicationOut,
)
async def reject_staff_application(
    organization_id: uuid.UUID,
    application_id: uuid.UUID,
    data: ApplicationReject,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(require_role(MembershipRole.OWNER, MembershipRole.ADMIN)),
):
    application = await application_service.reject_staff_application(
        db, organization_id, application_id, current_user, data.reason
    )
    return await _staff_out(db, application)


# --- Business applications (apply to list a new business) -----------------


@router.post("/applications/business", response_model=BusinessApplicationOut, status_code=status.HTTP_201_CREATED)
async def submit_business_application(
    data: BusinessApplicationCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    application = await application_service.create_business_application(db, current_user, data)
    return await _business_out(db, application)


@router.get("/applications/business/mine", response_model=List[BusinessApplicationOut])
async def my_business_applications(current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    applications = await application_service.list_my_business_applications(db, current_user.id)
    return [await _business_out(db, a) for a in applications]


@router.get("/platform/applications/business", response_model=List[BusinessApplicationOut])
async def pending_business_applications(
    db: AsyncSession = Depends(get_db), _admin: User = Depends(require_platform_admin)
):
    applications = await application_service.list_pending_business_applications(db)
    return [await _business_out(db, a) for a in applications]


@router.post("/platform/applications/business/{application_id}/approve", response_model=BusinessApplicationOut)
async def approve_business_application(
    application_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_platform_admin),
):
    application = await application_service.approve_business_application(db, application_id, admin)
    return await _business_out(db, application)


@router.post("/platform/applications/business/{application_id}/reject", response_model=BusinessApplicationOut)
async def reject_business_application(
    application_id: uuid.UUID,
    data: ApplicationReject,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_platform_admin),
):
    application = await application_service.reject_business_application(db, application_id, admin, data.reason)
    return await _business_out(db, application)
