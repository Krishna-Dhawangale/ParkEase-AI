"""Phase 1 Engine 02: self-healing booking reallocation metadata.

Revision ID: 0003_phase1_engine02
Revises: 0002_phase0_foundations
Create Date: 2026-12-04 19:25:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "0003_phase1_engine02"
down_revision: Union[str, None] = "0002_phase0_foundations"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "bookings",
        sa.Column("original_slot_id", sa.String(), nullable=True),
    )
    op.create_foreign_key(
        "fk_bookings_original_slot_id_parking_slots",
        "bookings",
        "parking_slots",
        ["original_slot_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_bookings_original_slot_id",
        "bookings",
        ["original_slot_id"],
    )
    op.add_column(
        "bookings",
        sa.Column("reallocated_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "bookings",
        sa.Column("reallocation_reason", sa.String(), nullable=True),
    )
    op.add_column(
        "bookings",
        sa.Column("reallocation_status", sa.String(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("bookings", "reallocation_status")
    op.drop_column("bookings", "reallocation_reason")
    op.drop_column("bookings", "reallocated_at")
    op.drop_index("ix_bookings_original_slot_id", table_name="bookings")
    op.drop_constraint("fk_bookings_original_slot_id_parking_slots", "bookings", type_="foreignkey")
    op.drop_column("bookings", "original_slot_id")
