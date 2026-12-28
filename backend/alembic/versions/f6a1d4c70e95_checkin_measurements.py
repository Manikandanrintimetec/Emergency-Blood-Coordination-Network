"""measurements recorded at donor check-in

Revision ID: f6a1d4c70e95
Revises: e5f0c3b69d84
Create Date: 2026-12-28
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "f6a1d4c70e95"
down_revision: Union[str, None] = "e5f0c3b69d84"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_COLUMNS = (
    ("weight_kg", sa.Float),
    ("systolic_bp", sa.Integer),
    ("diastolic_bp", sa.Integer),
    ("pulse_bpm", sa.Integer),
    ("temperature_c", sa.Float),
)


def upgrade() -> None:
    for name, kind in _COLUMNS:
        op.add_column("donation_appointments", sa.Column(name, kind(), nullable=True))


def downgrade() -> None:
    for name, _kind in reversed(_COLUMNS):
        op.drop_column("donation_appointments", name)
