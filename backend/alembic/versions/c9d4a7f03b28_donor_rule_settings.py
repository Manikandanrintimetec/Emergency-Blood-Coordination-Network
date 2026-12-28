"""configurable donor invitation and eligibility rules

Revision ID: c9d4a7f03b28
Revises: b8c3f6e92a17
Create Date: 2026-12-28
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c9d4a7f03b28"
down_revision: Union[str, None] = "b8c3f6e92a17"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

COLUMNS = {
    "donor_invites_per_unit": "3",
    "donor_max_invites_per_week": "2",
    "donor_min_age": "18",
    "donor_max_age": "65",
    "donor_min_weight_kg": "50",
    "donor_min_gap_days": "90",
}


def upgrade() -> None:
    for name, default in COLUMNS.items():
        op.add_column("network_config", sa.Column(name, sa.Integer(), nullable=False, server_default=default))


def downgrade() -> None:
    for name in reversed(COLUMNS):
        op.drop_column("network_config", name)
