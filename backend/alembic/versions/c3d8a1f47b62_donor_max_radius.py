"""donor outreach distance limit

Revision ID: c3d8a1f47b62
Revises: b7c1e4a90d21
Create Date: 2026-12-28
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c3d8a1f47b62"
down_revision: Union[str, None] = "b7c1e4a90d21"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "network_config",
        sa.Column("donor_max_radius_km", sa.Integer(), nullable=False, server_default="50"),
    )


def downgrade() -> None:
    op.drop_column("network_config", "donor_max_radius_km")
