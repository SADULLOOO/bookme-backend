import uuid
from datetime import datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.application import BusinessApplication, StaffApplication
from app.models.branch import Branch
from app.models.enums import ApplicationStatus, MembershipRole, NotificationKind
from app.models.membership import OrganizationMembership
from app.models.organization import Organization
from app.models.service import Service
from app.models.staff import StaffProfile, StaffService
from app.models.user import User
from app.schemas.application import BusinessApplicationCreate, StaffApplicationCreate
from app.schemas.organization import OrganizationCreate
from app.services import notification_hub, organization_service


async def _org_owner_user_ids(db: AsyncSession, organization_id: uuid.UUID) -> list[uuid.UUID]:
    result = await db.execute(
        select(OrganizationMembership.user_id).where(
            OrganizationMembership.organization_id == organization_id,
            OrganizationMembership.role == MembershipRole.OWNER,
            OrganizationMembership.is_active.is_(True),
        )
    )
    return [row[0] for row in result.all()]


async def _platform_admin_user_ids(db: AsyncSession) -> list[uuid.UUID]:
    result = await db.execute(select(User.id).where(User.is_platform_admin.is_(True)))
    return [row[0] for row in result.all()]


# ---------------------------------------------------------------------------
# Staff applications — apply to work at an existing business.
# ---------------------------------------------------------------------------


async def create_staff_application(
    db: AsyncSession, applicant: User, data: StaffApplicationCreate
) -> StaffApplication:
    organization = await db.get(Organization, data.organization_id)
    if organization is None or not organization.is_active:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Business not found")

    existing = await db.scalar(
        select(StaffApplication).where(
            StaffApplication.applicant_id == applicant.id,
            StaffApplication.organization_id == data.organization_id,
            StaffApplication.status == ApplicationStatus.PENDING,
        )
    )
    if existing is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="You already have a pending application here")

    application = StaffApplication(
        applicant_id=applicant.id,
        organization_id=data.organization_id,
        desired_title=data.desired_title,
        cv_url=data.cv_url,
        experience=data.experience,
    )
    db.add(application)
    await db.commit()
    await db.refresh(application)

    for owner_id in await _org_owner_user_ids(db, data.organization_id):
        await notification_hub.push(
            db,
            owner_id,
            NotificationKind.STAFF_APPLICATION_RECEIVED,
            f"New application — {applicant.full_name}",
            f"Applied for {data.desired_title}",
            link="/app/members",
            title_key="notif.staffApplicationReceived.title",
            body_key="notif.staffApplicationReceived.body",
            params={"applicant": applicant.full_name, "title": data.desired_title},
        )
    return application


async def list_my_staff_applications(db: AsyncSession, applicant_id: uuid.UUID) -> list[StaffApplication]:
    result = await db.execute(
        select(StaffApplication)
        .where(StaffApplication.applicant_id == applicant_id)
        .order_by(StaffApplication.created_at.desc())
    )
    return list(result.scalars().all())


async def list_staff_applications_for_org(db: AsyncSession, organization_id: uuid.UUID) -> list[StaffApplication]:
    result = await db.execute(
        select(StaffApplication)
        .where(StaffApplication.organization_id == organization_id, StaffApplication.status == ApplicationStatus.PENDING)
        .order_by(StaffApplication.created_at)
    )
    return list(result.scalars().all())


async def _get_staff_application_or_404(
    db: AsyncSession, organization_id: uuid.UUID, application_id: uuid.UUID
) -> StaffApplication:
    application = await db.get(StaffApplication, application_id)
    if application is None or application.organization_id != organization_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application not found")
    if application.status != ApplicationStatus.PENDING:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This application was already reviewed")
    return application


async def approve_staff_application(
    db: AsyncSession, organization_id: uuid.UUID, application_id: uuid.UUID, reviewer: User
) -> StaffApplication:
    application = await _get_staff_application_or_404(db, organization_id, application_id)

    branch_id = await db.scalar(
        select(Branch.id).where(Branch.organization_id == organization_id, Branch.is_active.is_(True)).limit(1)
    )
    if branch_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Add a branch to your business before accepting staff applications",
        )

    membership = await db.scalar(
        select(OrganizationMembership).where(
            OrganizationMembership.user_id == application.applicant_id,
            OrganizationMembership.organization_id == organization_id,
        )
    )
    if membership is None:
        membership = OrganizationMembership(
            user_id=application.applicant_id, organization_id=organization_id, role=MembershipRole.STAFF
        )
        db.add(membership)
        await db.flush()
    else:
        membership.role = MembershipRole.STAFF
        membership.is_active = True

    existing_profile = await db.scalar(select(StaffProfile).where(StaffProfile.membership_id == membership.id))
    if existing_profile is None:
        new_profile = StaffProfile(membership_id=membership.id, branch_id=branch_id, title=application.desired_title)
        db.add(new_profile)
        await db.flush()
        # New hires start bookable on whatever services the business already
        # offers — the owner can unassign individual ones from the Services
        # page afterward, but nothing should require an extra manual step
        # just to become bookable at all.
        active_service_ids = await db.scalars(
            select(Service.id).where(Service.organization_id == organization_id, Service.is_active.is_(True))
        )
        for service_id in active_service_ids:
            db.add(StaffService(staff_id=new_profile.id, service_id=service_id))

    application.status = ApplicationStatus.APPROVED
    application.reviewed_by_id = reviewer.id
    application.reviewed_at = datetime.now(timezone.utc)
    application.created_membership_id = membership.id
    await db.commit()
    await db.refresh(application)

    organization = await db.get(Organization, organization_id)
    org_name = organization.name if organization else "the business"
    await notification_hub.push(
        db,
        application.applicant_id,
        NotificationKind.STAFF_APPLICATION_APPROVED,
        f"You're hired at {org_name}",
        f"Welcome aboard as {application.desired_title}",
        link="/app/home",
        title_key="notif.staffApplicationApproved.title",
        body_key="notif.staffApplicationApproved.body",
        params={"org": org_name, "title": application.desired_title},
    )
    for admin_id in await _platform_admin_user_ids(db):
        await notification_hub.push(
            db,
            admin_id,
            NotificationKind.STAFF_HIRED_PLATFORM_NOTICE,
            f"{org_name} added a new employee",
            f"{application.desired_title}: an application was accepted",
            link="/app/platform",
            title_key="notif.staffHiredPlatformNotice.title",
            body_key="notif.staffHiredPlatformNotice.body",
            params={"org": org_name},
        )
    return application


async def reject_staff_application(
    db: AsyncSession, organization_id: uuid.UUID, application_id: uuid.UUID, reviewer: User, reason: str | None
) -> StaffApplication:
    application = await _get_staff_application_or_404(db, organization_id, application_id)
    application.status = ApplicationStatus.REJECTED
    application.rejection_reason = reason
    application.reviewed_by_id = reviewer.id
    application.reviewed_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(application)

    organization = await db.get(Organization, organization_id)
    await notification_hub.push(
        db,
        application.applicant_id,
        NotificationKind.STAFF_APPLICATION_REJECTED,
        f"Application update — {organization.name if organization else 'a business'}",
        reason or "Your application wasn't accepted this time.",
        title_key="notif.staffApplicationRejected.title",
        body_key="notif.staffApplicationRejected.body",
        params={"org": organization.name if organization else ""},
    )
    return application


# ---------------------------------------------------------------------------
# Business applications — apply to list a new business on the platform.
# ---------------------------------------------------------------------------

MAX_OWNED_BUSINESSES = 3


async def _owned_or_pending_business_count(db: AsyncSession, applicant_id: uuid.UUID) -> int:
    owned = await db.scalar(
        select(func.count())
        .select_from(OrganizationMembership)
        .where(
            OrganizationMembership.user_id == applicant_id,
            OrganizationMembership.role == MembershipRole.OWNER,
            OrganizationMembership.is_active.is_(True),
        )
    )
    pending = await db.scalar(
        select(func.count())
        .select_from(BusinessApplication)
        .where(
            BusinessApplication.applicant_id == applicant_id,
            BusinessApplication.status == ApplicationStatus.PENDING,
        )
    )
    return (owned or 0) + (pending or 0)


async def create_business_application(
    db: AsyncSession, applicant: User, data: BusinessApplicationCreate
) -> BusinessApplication:
    existing = await db.scalar(
        select(BusinessApplication).where(
            BusinessApplication.applicant_id == applicant.id,
            BusinessApplication.status == ApplicationStatus.PENDING,
        )
    )
    if existing is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="You already have a pending business application")

    if await _owned_or_pending_business_count(db, applicant.id) >= MAX_OWNED_BUSINESSES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"You can own at most {MAX_OWNED_BUSINESSES} businesses on BookMe",
        )

    application = BusinessApplication(
        applicant_id=applicant.id,
        business_name=data.business_name,
        business_type=data.business_type,
        contact_phone=data.contact_phone,
        cv_url=data.cv_url,
        experience=data.experience,
    )
    db.add(application)
    await db.commit()
    await db.refresh(application)

    for admin_id in await _platform_admin_user_ids(db):
        await notification_hub.push(
            db,
            admin_id,
            NotificationKind.BUSINESS_APPLICATION_RECEIVED,
            f"New business application — {data.business_name}",
            f"{applicant.full_name} wants to list a {data.business_type} business",
            link="/app/platform?tab=applications",
            title_key="notif.businessApplicationReceived.title",
            body_key="notif.businessApplicationReceived.body",
            params={"business": data.business_name, "applicant": applicant.full_name},
        )
    return application


async def list_my_business_applications(db: AsyncSession, applicant_id: uuid.UUID) -> list[BusinessApplication]:
    result = await db.execute(
        select(BusinessApplication)
        .where(BusinessApplication.applicant_id == applicant_id)
        .order_by(BusinessApplication.created_at.desc())
    )
    return list(result.scalars().all())


async def list_pending_business_applications(db: AsyncSession) -> list[BusinessApplication]:
    result = await db.execute(
        select(BusinessApplication)
        .where(BusinessApplication.status == ApplicationStatus.PENDING)
        .order_by(BusinessApplication.created_at)
    )
    return list(result.scalars().all())


async def _get_business_application_or_404(db: AsyncSession, application_id: uuid.UUID) -> BusinessApplication:
    application = await db.get(BusinessApplication, application_id)
    if application is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application not found")
    if application.status != ApplicationStatus.PENDING:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This application was already reviewed")
    return application


async def approve_business_application(
    db: AsyncSession, application_id: uuid.UUID, reviewer: User
) -> BusinessApplication:
    application = await _get_business_application_or_404(db, application_id)
    applicant = await db.get(User, application.applicant_id)

    organization = await organization_service.create_organization(
        db,
        OrganizationCreate(
            name=application.business_name,
            business_type=application.business_type,
            contact_email=applicant.email,
            contact_phone=application.contact_phone,
        ),
        applicant,
    )

    application.status = ApplicationStatus.APPROVED
    application.reviewed_by_id = reviewer.id
    application.reviewed_at = datetime.now(timezone.utc)
    application.created_organization_id = organization.id
    await db.commit()
    await db.refresh(application)

    await notification_hub.push(
        db,
        application.applicant_id,
        NotificationKind.BUSINESS_APPLICATION_APPROVED,
        f"{application.business_name} is live",
        "Your business was approved — sign in to start setting it up.",
        link="/app/dashboard",
        title_key="notif.businessApplicationApproved.title",
        body_key="notif.businessApplicationApproved.body",
        params={"business": application.business_name},
    )
    return application


async def reject_business_application(
    db: AsyncSession, application_id: uuid.UUID, reviewer: User, reason: str | None
) -> BusinessApplication:
    application = await _get_business_application_or_404(db, application_id)
    application.status = ApplicationStatus.REJECTED
    application.rejection_reason = reason
    application.reviewed_by_id = reviewer.id
    application.reviewed_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(application)

    await notification_hub.push(
        db,
        application.applicant_id,
        NotificationKind.BUSINESS_APPLICATION_REJECTED,
        f"Application update — {application.business_name}",
        reason or "Your business application wasn't approved this time.",
        title_key="notif.businessApplicationRejected.title",
        body_key="notif.businessApplicationRejected.body",
        params={"business": application.business_name},
    )
    return application
