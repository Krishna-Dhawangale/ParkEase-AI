"""Add two-OTP exit verification and overstay payment settlement fields.

Revision ID: 0006_two_otp_exit
Revises: 0005_phase4_engine01
Create Date: 2026-12-05 00:25:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0006_two_otp_exit"
down_revision: Union[str, None] = "0005_phase4_engine01"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "bookings",
        sa.Column("exit_otp", sa.String(), nullable=True),
    )
    op.add_column(
        "bookings",
        sa.Column("overstay_paid_amount", sa.Float(), nullable=False, server_default="0.0"),
    )


def downgrade() -> None:
    op.drop_column("bookings", "overstay_paid_amount")
    op.drop_column("bookings", "exit_otp")
