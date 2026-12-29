"""document upload, substitution flag, emergency release, and OTP challenges

Revision ID: a1c8e2f09b34
Revises: c9d4a7f03b28
Create Date: 2026-12-28
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a1c8e2f09b34"
down_revision: Union[str, None] = "c9d4a7f03b28"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _inspector():
    return sa.inspect(op.get_bind())


def upgrade() -> None:
    inspector = _inspector()
    request_cols = {col["name"] for col in inspector.get_columns("requests")}
    if "allow_compatible_substitution" not in request_cols:
        op.add_column(
            "requests",
            sa.Column("allow_compatible_substitution", sa.Boolean(), nullable=False, server_default=sa.false()),
        )

    tables = set(inspector.get_table_names())
    if "request_documents" not in tables:
        op.create_table(
            "request_documents",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("request_id", sa.Integer(), sa.ForeignKey("requests.id"), nullable=False),
            sa.Column("original_name", sa.String(255), nullable=False),
            sa.Column("stored_name", sa.String(255), nullable=False, unique=True),
            sa.Column("content_type", sa.String(128), nullable=False),
            sa.Column("size_bytes", sa.Integer(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        )
    indexes = {idx["name"] for idx in _inspector().get_indexes("request_documents")}
    if "ix_request_documents_request_id" not in indexes:
        op.create_index("ix_request_documents_request_id", "request_documents", ["request_id"])

    if "emergency_releases" not in tables:
        op.create_table(
            "emergency_releases",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("request_id", sa.Integer(), sa.ForeignKey("requests.id"), nullable=False, unique=True),
            sa.Column("recorded_by_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("reason", sa.String(500), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        )

    if "otp_challenges" not in tables:
        op.create_table(
            "otp_challenges",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("email", sa.String(255), nullable=False),
            sa.Column("purpose", sa.String(32), nullable=False),
            sa.Column("public_code", sa.String(32), nullable=True),
            sa.Column("code_hash", sa.String(128), nullable=False),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        )
    indexes = {idx["name"] for idx in _inspector().get_indexes("otp_challenges")}
    if "ix_otp_challenges_email" not in indexes:
        op.create_index("ix_otp_challenges_email", "otp_challenges", ["email"])


def downgrade() -> None:
    inspector = _inspector()
    tables = set(inspector.get_table_names())
    if "otp_challenges" in tables:
        indexes = {idx["name"] for idx in inspector.get_indexes("otp_challenges")}
        if "ix_otp_challenges_email" in indexes:
            op.drop_index("ix_otp_challenges_email", table_name="otp_challenges")
        op.drop_table("otp_challenges")
    if "emergency_releases" in tables:
        op.drop_table("emergency_releases")
    if "request_documents" in tables:
        indexes = {idx["name"] for idx in inspector.get_indexes("request_documents")}
        if "ix_request_documents_request_id" in indexes:
            op.drop_index("ix_request_documents_request_id", table_name="request_documents")
        op.drop_table("request_documents")
    request_cols = {col["name"] for col in inspector.get_columns("requests")}
    if "allow_compatible_substitution" in request_cols:
        op.drop_column("requests", "allow_compatible_substitution")
