"""Phase 2 Engine 03: predicted_buffer_minutes column on bookings.

Revision ID: 0004_phase2_engine03
Revises: 0003_phase1_engine02
Create Date: 2026-12-04 20:55:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0004_phase2_engine03"
down_revision: Union[str, None] = "0003_phase1_engine02"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "bookings",
        sa.Column("predicted_buffer_minutes", sa.Integer(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_column("bookings", "predicted_buffer_minutes")
