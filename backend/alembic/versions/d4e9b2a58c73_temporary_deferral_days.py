"""temporary donor deferral length

Revision ID: d4e9b2a58c73
Revises: c3d8a1f47b62
Create Date: 2026-12-28
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d4e9b2a58c73"
down_revision: Union[str, None] = "c3d8a1f47b62"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "network_config",
        sa.Column("temporary_deferral_days", sa.Integer(), nullable=False, server_default="90"),
    )


def downgrade() -> None:
    op.drop_column("network_config", "temporary_deferral_days")
