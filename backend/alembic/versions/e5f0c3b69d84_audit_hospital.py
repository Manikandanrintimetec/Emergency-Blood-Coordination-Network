"""hospital scope for system audit entries

Revision ID: e5f0c3b69d84
Revises: d4e9b2a58c73
Create Date: 2026-12-28
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "e5f0c3b69d84"
down_revision: Union[str, None] = "d4e9b2a58c73"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("audit_logs", sa.Column("hospital_id", sa.Integer(), sa.ForeignKey("hospitals.id"), nullable=True))
    op.create_index("ix_audit_logs_hospital_id", "audit_logs", ["hospital_id"])


def downgrade() -> None:
    op.drop_index("ix_audit_logs_hospital_id", table_name="audit_logs")
    op.drop_column("audit_logs", "hospital_id")
