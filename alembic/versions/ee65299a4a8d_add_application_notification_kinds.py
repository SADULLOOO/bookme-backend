"""add application notification kinds

Revision ID: ee65299a4a8d
Revises: 25a754d679d1
Create Date: 2026-08-04 04:15:46.662311

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'ee65299a4a8d'
down_revision: Union[str, None] = '25a754d679d1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Postgres enums can't drop values, so downgrade is a no-op. Labels match
    # the Python enum members' NAMEs (uppercase), same convention as every
    # other notification_kind migration.
    for label in (
        "STAFF_APPLICATION_RECEIVED",
        "STAFF_APPLICATION_APPROVED",
        "STAFF_APPLICATION_REJECTED",
        "BUSINESS_APPLICATION_RECEIVED",
        "BUSINESS_APPLICATION_APPROVED",
        "BUSINESS_APPLICATION_REJECTED",
        "STAFF_HIRED_PLATFORM_NOTICE",
    ):
        op.execute(f"ALTER TYPE notification_kind ADD VALUE IF NOT EXISTS '{label}'")


def downgrade() -> None:
    pass
