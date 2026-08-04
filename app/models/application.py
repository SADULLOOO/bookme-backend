import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, Enum, ForeignKey, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.enums import ApplicationStatus
from app.models.mixins import TimestampMixin, UUIDPKMixin


class StaffApplication(UUIDPKMixin, TimestampMixin, Base):
    """A user applying to work at an existing business. Reviewed by that
    business's owner/admin — approval creates the real membership + staff
    profile; nothing about the applicant is trusted until then."""

    __tablename__ = "staff_applications"

    applicant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"))
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE")
    )
    desired_title: Mapped[str] = mapped_column(String(255))
    # A real uploaded PDF — free text alone made "Senior" one keystroke away
    # for anyone, so this is the actual credential the reviewer checks.
    # Nullable at the DB level only for rows submitted before this field
    # existed (see UserCreate.phone for the same pattern) — the Create
    # schema requires it for every new submission.
    cv_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    experience: Mapped[Optional[str]] = mapped_column(String(4000), nullable=True)
    status: Mapped[ApplicationStatus] = mapped_column(
        Enum(ApplicationStatus, name="application_status", create_type=False), default=ApplicationStatus.PENDING
    )
    rejection_reason: Mapped[Optional[str]] = mapped_column(String(1000), nullable=True)
    reviewed_by_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    reviewed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_membership_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organization_memberships.id", ondelete="SET NULL"), nullable=True
    )

    applicant: Mapped["User"] = relationship(foreign_keys=[applicant_id])
    organization: Mapped["Organization"] = relationship()
    reviewer: Mapped[Optional["User"]] = relationship(foreign_keys=[reviewed_by_id])


class BusinessApplication(UUIDPKMixin, TimestampMixin, Base):
    """A user applying to list their own business on the platform. Reviewed
    by a platform admin — approval creates the real Organization + OWNER
    membership. Nothing is public or bookable until then."""

    __tablename__ = "business_applications"

    applicant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"))
    business_name: Mapped[str] = mapped_column(String(255))
    business_type: Mapped[str] = mapped_column(String(100))
    contact_phone: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    cv_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    experience: Mapped[Optional[str]] = mapped_column(String(4000), nullable=True)
    status: Mapped[ApplicationStatus] = mapped_column(
        Enum(ApplicationStatus, name="application_status", create_type=False), default=ApplicationStatus.PENDING
    )
    rejection_reason: Mapped[Optional[str]] = mapped_column(String(1000), nullable=True)
    reviewed_by_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    reviewed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_organization_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="SET NULL"), nullable=True
    )

    applicant: Mapped["User"] = relationship(foreign_keys=[applicant_id])
    reviewer: Mapped[Optional["User"]] = relationship(foreign_keys=[reviewed_by_id])
    created_organization: Mapped[Optional["Organization"]] = relationship()
