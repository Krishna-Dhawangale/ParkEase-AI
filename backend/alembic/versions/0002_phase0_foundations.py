"""Phase 0 foundations: OTP lockout, overstay billing, and per-facility device key.

Revision ID: 0002_phase0_foundations
Revises: 68ff00af278c
Create Date: 2026-12-03 10:40:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "0002_phase0_foundations"
down_revision: Union[str, None] = "68ff00af278c"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "bookings",
        sa.Column("failed_otp_attempts", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "bookings",
        sa.Column("otp_locked_until", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "bookings",
        sa.Column("overstay_minutes", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "bookings",
        sa.Column("overstay_fee", sa.Float(), nullable=False, server_default="0.0"),
    )
    op.add_column(
        "bookings",
        sa.Column("payment_due", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column(
        "facilities",
        sa.Column("device_api_key_hash", sa.String(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("facilities", "device_api_key_hash")
    op.drop_column("bookings", "payment_due")
    op.drop_column("bookings", "overstay_fee")
    op.drop_column("bookings", "overstay_minutes")
    op.drop_column("bookings", "otp_locked_until")
    op.drop_column("bookings", "failed_otp_attempts")
