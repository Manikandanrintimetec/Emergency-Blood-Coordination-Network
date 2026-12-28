"""pledge contact and appointment, share link expiry, allocation time and family calls

Revision ID: a7b2e5d81f06
Revises: f6a1d4c70e95
Create Date: 2026-12-28
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a7b2e5d81f06"
down_revision: Union[str, None] = "f6a1d4c70e95"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("requests", sa.Column("fully_allocated_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("requests", sa.Column("family_calls", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("share_links", sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("pledges", sa.Column("contact_encrypted", sa.Text(), nullable=True))
    op.add_column(
        "pledges",
        sa.Column("appointment_id", sa.Integer(), sa.ForeignKey("donation_appointments.id"), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("pledges", "appointment_id")
    op.drop_column("pledges", "contact_encrypted")
    op.drop_column("share_links", "expires_at")
    op.drop_column("requests", "family_calls")
    op.drop_column("requests", "fully_allocated_at")
