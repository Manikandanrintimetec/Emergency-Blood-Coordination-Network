"""initial_schema

Revision ID: 6bf833d00594
Revises:
Create Date: 2026-12-15 16:54:59.795109

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "6bf833d00594"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "hospitals",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(255), nullable=False, unique=True),
        sa.Column("licence_number", sa.String(128), nullable=False),
        sa.Column("address", sa.String(512), nullable=False),
        sa.Column("latitude", sa.Float(), nullable=False),
        sa.Column("longitude", sa.Float(), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="active"),
        sa.Column("is_blood_centre", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("stock_confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_table(
        "network_config",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("top_n_critical", sa.Integer(), server_default="5"),
        sa.Column("top_n_default", sa.Integer(), server_default="3"),
        sa.Column("radius_ladder_km", sa.String(128), server_default="10,25,50,100"),
        sa.Column("max_radius_km", sa.Integer(), server_default="100"),
        sa.Column("timeout_critical_minutes", sa.Integer(), server_default="5"),
        sa.Column("timeout_urgent_minutes", sa.Integer(), server_default="15"),
        sa.Column("timeout_normal_minutes", sa.Integer(), server_default="45"),
        sa.Column("hold_critical_minutes", sa.Integer(), server_default="20"),
        sa.Column("hold_urgent_minutes", sa.Integer(), server_default="45"),
        sa.Column("hold_normal_minutes", sa.Integer(), server_default="240"),
        sa.Column("stale_stock_warning_hours", sa.Integer(), server_default="12"),
        sa.Column("stale_stock_exclude_hours", sa.Integer(), server_default="72"),
        sa.Column("donor_lead_time_hours", sa.Integer(), server_default="72"),
        sa.Column("tracking_link_ttl_hours", sa.Integer(), server_default="72"),
    )
    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("email", sa.String(255), nullable=False, unique=True),
        sa.Column("full_name", sa.String(255), nullable=False),
        sa.Column("hashed_password", sa.String(255), nullable=False),
        sa.Column("hospital_id", sa.Integer(), sa.ForeignKey("hospitals.id"), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_users_email", "users", ["email"])
    op.create_table(
        "user_roles",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("role", sa.String(64), nullable=False),
        sa.UniqueConstraint("user_id", "role", name="uq_user_role"),
    )
    op.create_table(
        "blood_units",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("unit_code", sa.String(64), nullable=False, unique=True),
        sa.Column("hospital_id", sa.Integer(), sa.ForeignKey("hospitals.id"), nullable=False),
        sa.Column("blood_group", sa.String(8), nullable=False),
        sa.Column("component", sa.String(32), nullable=False),
        sa.Column("expires_at", sa.Date(), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="Available"),
        sa.Column("donation_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_blood_units_unit_code", "blood_units", ["unit_code"])
    op.create_index("ix_blood_units_blood_group", "blood_units", ["blood_group"])
    op.create_index("ix_blood_units_component", "blood_units", ["component"])
    op.create_index("ix_blood_units_status", "blood_units", ["status"])
    op.create_table(
        "requests",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("public_code", sa.String(32), nullable=False, unique=True),
        sa.Column("hospital_id", sa.Integer(), sa.ForeignKey("hospitals.id"), nullable=False),
        sa.Column("created_by_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("blood_group", sa.String(8), nullable=False),
        sa.Column("component", sa.String(32), nullable=False),
        sa.Column("units_required", sa.Integer(), nullable=False),
        sa.Column("priority", sa.String(16), nullable=False),
        sa.Column("needed_by", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(64), nullable=False, server_default="Searching"),
        sa.Column("current_radius_km", sa.Integer(), server_default="10"),
        sa.Column("current_wave", sa.Integer(), server_default="0"),
        sa.Column("remaining_shortage", sa.Integer(), server_default="0"),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("patient_ref", sa.String(128), nullable=True),
        sa.Column("is_public_submission", sa.Boolean(), server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_requests_public_code", "requests", ["public_code"])
    op.create_table(
        "offers",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("request_id", sa.Integer(), sa.ForeignKey("requests.id"), nullable=False),
        sa.Column("hospital_id", sa.Integer(), sa.ForeignKey("hospitals.id"), nullable=False),
        sa.Column("wave", sa.Integer(), nullable=False),
        sa.Column("radius_km", sa.Integer(), nullable=False),
        sa.Column("units_requested", sa.Integer(), nullable=False),
        sa.Column("units_accepted", sa.Integer(), server_default="0"),
        sa.Column("status", sa.String(32), server_default="Open"),
        sa.Column("reject_reason", sa.String(512), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_offers_request_id", "offers", ["request_id"])
    op.create_table(
        "reservations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("request_id", sa.Integer(), sa.ForeignKey("requests.id"), nullable=False),
        sa.Column("unit_id", sa.Integer(), sa.ForeignKey("blood_units.id"), nullable=False),
        sa.Column("hospital_id", sa.Integer(), sa.ForeignKey("hospitals.id"), nullable=False),
        sa.Column("status", sa.String(32), server_default="Active"),
        sa.Column("hold_expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_reservations_request_id", "reservations", ["request_id"])
    # One live reservation per unit; released and expired ones are history.
    op.create_index(
        "uq_reservations_live_unit",
        "reservations",
        ["unit_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('Active', 'Committed')"),
        sqlite_where=sa.text("status IN ('Active', 'Committed')"),
    )
    op.create_table(
        "transfers",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("reservation_id", sa.Integer(), sa.ForeignKey("reservations.id"), nullable=False, unique=True),
        sa.Column("from_hospital_id", sa.Integer(), sa.ForeignKey("hospitals.id"), nullable=False),
        sa.Column("to_hospital_id", sa.Integer(), sa.ForeignKey("hospitals.id"), nullable=False),
        sa.Column("status", sa.String(32), server_default="Pending dispatch"),
        sa.Column("dispatched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_table(
        "donors",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False, unique=True),
        sa.Column("blood_group", sa.String(8), nullable=False),
        sa.Column("home_pincode", sa.String(16), nullable=False),
        sa.Column("last_donation_date", sa.Date(), nullable=True),
        sa.Column("available", sa.Boolean(), server_default=sa.true()),
        sa.Column("consent", sa.Boolean(), server_default=sa.true()),
    )
    op.create_table(
        "donor_alerts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("request_id", sa.Integer(), sa.ForeignKey("requests.id"), nullable=False),
        sa.Column("donor_id", sa.Integer(), sa.ForeignKey("donors.id"), nullable=False),
        sa.Column("status", sa.String(32), server_default="Invited"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_table(
        "donation_appointments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("donor_alert_id", sa.Integer(), sa.ForeignKey("donor_alerts.id"), nullable=False),
        sa.Column("blood_centre_id", sa.Integer(), sa.ForeignKey("hospitals.id"), nullable=False),
        sa.Column("slot_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(32), server_default="Booked"),
    )
    op.create_table(
        "donor_screenings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("appointment_id", sa.Integer(), sa.ForeignKey("donation_appointments.id"), nullable=False, unique=True),
        sa.Column("questionnaire_complete", sa.Boolean(), server_default=sa.false()),
        sa.Column("haemoglobin_g_dl", sa.Float(), nullable=True),
        sa.Column("decision", sa.String(32), nullable=False),
        sa.Column("decided_by_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_table(
        "donations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("appointment_id", sa.Integer(), sa.ForeignKey("donation_appointments.id"), nullable=False),
        sa.Column("donor_id", sa.Integer(), sa.ForeignKey("donors.id"), nullable=False),
        sa.Column("hospital_id", sa.Integer(), sa.ForeignKey("hospitals.id"), nullable=False),
        sa.Column("collected_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_table(
        "unit_test_results",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("unit_id", sa.Integer(), sa.ForeignKey("blood_units.id"), nullable=False),
        sa.Column("grouping_ok", sa.Boolean(), nullable=False),
        sa.Column("infection_screen_ok", sa.Boolean(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("recorded_by_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_table(
        "tracking_links",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("request_id", sa.Integer(), sa.ForeignKey("requests.id"), nullable=False),
        sa.Column("token_hash", sa.String(128), nullable=False, unique=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_tracking_links_token_hash", "tracking_links", ["token_hash"])
    op.create_table(
        "notifications",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("hospital_id", sa.Integer(), sa.ForeignKey("hospitals.id"), nullable=True),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("is_read", sa.Boolean(), server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_table(
        "audit_logs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("actor_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("action", sa.String(128), nullable=False),
        sa.Column("entity_type", sa.String(64), nullable=False),
        sa.Column("entity_id", sa.String(64), nullable=False),
        sa.Column("meta_json", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )


def downgrade() -> None:
    for table in [
        "audit_logs",
        "notifications",
        "tracking_links",
        "unit_test_results",
        "donations",
        "donor_screenings",
        "donation_appointments",
        "donor_alerts",
        "donors",
        "transfers",
        "reservations",
        "offers",
        "requests",
        "blood_units",
        "user_roles",
        "users",
        "network_config",
        "hospitals",
    ]:
        op.drop_table(table)
