"""gap columns for hold cutoff, donor invite timeout, and screening identity

Revision ID: b7c1e4a90d21
Revises: 6bf833d00594
Create Date: 2026-12-24
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b7c1e4a90d21"
down_revision: Union[str, None] = "6bf833d00594"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "network_config",
        sa.Column("hold_cutoff_before_needed_by_minutes", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "network_config",
        sa.Column("donor_invite_timeout_hours", sa.Integer(), nullable=False, server_default="24"),
    )
    op.add_column(
        "donor_screenings",
        sa.Column("identity_verified", sa.Boolean(), nullable=False, server_default=sa.true()),
    )


def downgrade() -> None:
    op.drop_column("donor_screenings", "identity_verified")
    op.drop_column("network_config", "donor_invite_timeout_hours")
    op.drop_column("network_config", "hold_cutoff_before_needed_by_minutes")
