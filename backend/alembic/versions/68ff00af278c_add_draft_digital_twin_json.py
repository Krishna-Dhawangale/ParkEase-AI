"""add_draft_digital_twin_json

Revision ID: 68ff00af278c
Revises: 
Create Date: 2026-08-17 11:10:18.319658

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '68ff00af278c'
down_revision: Union[str, None] = '0001_initial_schema'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('facilities', sa.Column('draft_digital_twin_json', sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column('facilities', 'draft_digital_twin_json')
