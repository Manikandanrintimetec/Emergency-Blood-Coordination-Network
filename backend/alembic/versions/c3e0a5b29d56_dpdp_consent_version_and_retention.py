"""add dpdp consent_version and consent_recorded_at

Revision ID: c3e0a5b29d56
Revises: b2d9f4a18c45
Create Date: 2026-12-30 20:15:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = "c3e0a5b29d56"
down_revision = "b2d9f4a18c45"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("donors", sa.Column("consent_version", sa.String(length=32), nullable=True))
    op.add_column("donors", sa.Column("consent_recorded_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("donors", "consent_recorded_at")
    op.drop_column("donors", "consent_version")
