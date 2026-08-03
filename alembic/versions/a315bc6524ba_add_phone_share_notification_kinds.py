"""add phone share notification kinds

Revision ID: a315bc6524ba
Revises: 0ad09cb682f3
Create Date: 2026-08-03 21:36:33.414230

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a315bc6524ba'
down_revision: Union[str, None] = '0ad09cb682f3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Postgres enums can't drop values, so downgrade is a no-op — the extra
    # labels just go unused if this migration is ever rolled back.
    #
    # Every existing label in this type is the Python enum member's NAME
    # (uppercase), not its .value — e.g. NotificationKind.BOOKING_CREATED
    # is stored as 'BOOKING_CREATED'. Match that convention here.
    #
    # STAFF_INVITED is included too: it was added to the Python enum by an
    # earlier change (the staff-invite feature) but a migration for it was
    # never written, so pushing that notification has been crashing with
    # "invalid input value for enum notification_kind" ever since — this
    # closes that gap at the same time.
    op.execute("ALTER TYPE notification_kind ADD VALUE IF NOT EXISTS 'STAFF_INVITED'")
    op.execute("ALTER TYPE notification_kind ADD VALUE IF NOT EXISTS 'PHONE_SHARE_REQUESTED'")
    op.execute("ALTER TYPE notification_kind ADD VALUE IF NOT EXISTS 'PHONE_SHARE_RESPONDED'")


def downgrade() -> None:
    pass
