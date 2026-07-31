"""add booking buffer snapshot columns

Revision ID: 089b82bd04c2
Revises: 1bd7d58894e9
Create Date: 2026-07-31 03:18:32.308835

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '089b82bd04c2'
down_revision: Union[str, None] = '1bd7d58894e9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'bookings', sa.Column('buffer_before_minutes', sa.Integer(), nullable=False, server_default='0')
    )
    op.add_column(
        'bookings', sa.Column('buffer_after_minutes', sa.Integer(), nullable=False, server_default='0')
    )
    op.alter_column('bookings', 'buffer_before_minutes', server_default=None)
    op.alter_column('bookings', 'buffer_after_minutes', server_default=None)

    # blocked_start/blocked_end are start_time/end_time widened by the buffers,
    # computed in Python at booking time (see app/services/booking_service.py).
    # A GENERATED column can't do this arithmetic itself: timestamptz +/- interval
    # is only STABLE in Postgres, not IMMUTABLE, so it's rejected for STORED
    # generated columns and for indexed expressions.
    op.add_column('bookings', sa.Column('blocked_start', sa.DateTime(timezone=True), nullable=True))
    op.add_column('bookings', sa.Column('blocked_end', sa.DateTime(timezone=True), nullable=True))
    op.execute("UPDATE bookings SET blocked_start = start_time, blocked_end = end_time WHERE blocked_start IS NULL")
    op.alter_column('bookings', 'blocked_start', nullable=False)
    op.alter_column('bookings', 'blocked_end', nullable=False)

    # DB-level double-booking guard: two ACTIVE bookings for the same staff can
    # never occupy overlapping time, including their buffer padding. This holds
    # even under concurrent requests racing each other — application-level
    # overlap checks alone cannot guarantee that. tstzrange(blocked_start, blocked_end)
    # is a pure range construction with no arithmetic, so it IS immutable/indexable.
    op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")
    op.execute(
        """
        ALTER TABLE bookings
        ADD CONSTRAINT no_overlapping_staff_bookings
        EXCLUDE USING gist (staff_id WITH =, tstzrange(blocked_start, blocked_end, '[)') WITH &&)
        WHERE (status NOT IN ('CANCELLED', 'NO_SHOW'))
        """
    )


def downgrade() -> None:
    op.execute("ALTER TABLE bookings DROP CONSTRAINT no_overlapping_staff_bookings")
    op.drop_column('bookings', 'blocked_end')
    op.drop_column('bookings', 'blocked_start')
    op.drop_column('bookings', 'buffer_after_minutes')
    op.drop_column('bookings', 'buffer_before_minutes')
