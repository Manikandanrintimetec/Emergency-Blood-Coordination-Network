"""awaiting clinical release before approval and released for dispatch after it

Revision ID: b8c3f6e92a17
Revises: a7b2e5d81f06
Create Date: 2026-12-28
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b8c3f6e92a17"
down_revision: Union[str, None] = "a7b2e5d81f06"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

requests = sa.table("requests", sa.column("status", sa.String))


def _rename(old: str, new: str) -> None:
    op.execute(requests.update().where(requests.c.status == old).values(status=new))


def upgrade() -> None:
    _rename("Awaiting clinical release", "Released for dispatch")
    _rename("Fully allocated", "Awaiting clinical release")


def downgrade() -> None:
    _rename("Awaiting clinical release", "Fully allocated")
    _rename("Released for dispatch", "Awaiting clinical release")
