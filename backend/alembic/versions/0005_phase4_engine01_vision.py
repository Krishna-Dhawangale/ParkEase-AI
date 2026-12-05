"""Phase 4 Engine 01: camera_calibrations table for Vision-Twin homography & streams.

Revision ID: 0005_phase4_engine01
Revises: 0004_phase2_engine03
Create Date: 2026-12-04 21:25:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0005_phase4_engine01"
down_revision: Union[str, None] = "0004_phase2_engine03"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "camera_calibrations",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("facility_id", sa.String(), nullable=False),
        sa.Column("floor_id", sa.String(), nullable=True),
        sa.Column("stream_url", sa.String(), nullable=False, server_default="0"),
        sa.Column("cam_points_json", sa.JSON(), nullable=False),
        sa.Column("twin_points_json", sa.JSON(), nullable=False),
        sa.Column("homography_matrix_json", sa.JSON(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(["facility_id"], ["facilities.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["floor_id"], ["floors.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_camera_calibrations_id", "camera_calibrations", ["id"], unique=False)
    op.create_index(
        "ix_camera_calibrations_facility_id",
        "camera_calibrations",
        ["facility_id"],
        unique=False,
    )
    op.create_index(
        "ix_camera_calibrations_floor_id",
        "camera_calibrations",
        ["floor_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_camera_calibrations_floor_id", table_name="camera_calibrations")
    op.drop_index("ix_camera_calibrations_facility_id", table_name="camera_calibrations")
    op.drop_index("ix_camera_calibrations_id", table_name="camera_calibrations")
    op.drop_table("camera_calibrations")
