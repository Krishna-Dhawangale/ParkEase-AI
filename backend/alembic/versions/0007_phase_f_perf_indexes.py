"""Add composite performance indexes for bookings, parking_slots, and facilities.

Revision ID: 0007_phase_f_perf_indexes
Revises: 0006_two_otp_exit
Create Date: 2026-12-05 01:41:00.000000

"""
from typing import Sequence, Union

from alembic import op


revision: str = "0007_phase_f_perf_indexes"
down_revision: Union[str, None] = "0006_two_otp_exit"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index(
        "ix_bookings_slot_status_window",
        "bookings",
        ["slot_id", "status", "start_time", "end_time"],
        unique=False,
    )
    op.create_index(
        "ix_bookings_facility_status",
        "bookings",
        ["facility_id", "status"],
        unique=False,
    )
    op.create_index(
        "ix_bookings_user_start",
        "bookings",
        ["user_id", "start_time"],
        unique=False,
    )
    op.create_index(
        "ix_bookings_status_expires",
        "bookings",
        ["status", "payment_expires_at"],
        unique=False,
    )
    op.create_index(
        "ix_parking_slots_facility_status",
        "parking_slots",
        ["facility_id", "status"],
        unique=False,
    )
    op.create_index(
        "ix_parking_slots_facility_floor",
        "parking_slots",
        ["facility_id", "floor_id"],
        unique=False,
    )
    op.create_index(
        "ix_facilities_status_created",
        "facilities",
        ["status", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_facilities_tenant_status",
        "facilities",
        ["tenant_id", "status"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_facilities_tenant_status", table_name="facilities")
    op.drop_index("ix_facilities_status_created", table_name="facilities")
    op.drop_index("ix_parking_slots_facility_floor", table_name="parking_slots")
    op.drop_index("ix_parking_slots_facility_status", table_name="parking_slots")
    op.drop_index("ix_bookings_status_expires", table_name="bookings")
    op.drop_index("ix_bookings_user_start", table_name="bookings")
    op.drop_index("ix_bookings_facility_status", table_name="bookings")
    op.drop_index("ix_bookings_slot_status_window", table_name="bookings")
