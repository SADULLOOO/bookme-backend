"""add missing notification_event enum values

Revision ID: 27fab2298b63
Revises: a83f3893fc3c
Create Date: 2026-08-01 01:19:25.455222

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '27fab2298b63'
down_revision: Union[str, None] = 'a83f3893fc3c'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Alembic autogenerate doesn't diff Enum member changes, only column/table
    # changes — these values were added to the Python enum across several
    # migrations without ever being added to the Postgres type itself.
    op.execute("ALTER TYPE notification_event ADD VALUE IF NOT EXISTS 'WAITLIST_AVAILABLE'")
    op.execute("ALTER TYPE notification_event ADD VALUE IF NOT EXISTS 'BOOKING_REMINDER_EARLY'")


def downgrade() -> None:
    # Postgres has no ALTER TYPE ... DROP VALUE; removing an enum value
    # requires rebuilding the type, which isn't worth it for a downgrade path.
    pass
