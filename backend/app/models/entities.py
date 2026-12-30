from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(255))
    hashed_password: Mapped[str] = mapped_column(String(255))
    hospital_id: Mapped[int | None] = mapped_column(ForeignKey("hospitals.id"), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    mfa_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    hospital: Mapped[Hospital | None] = relationship(back_populates="staff")
    roles: Mapped[list[UserRole]] = relationship(back_populates="user", cascade="all, delete-orphan")


class UserRole(Base):
    __tablename__ = "user_roles"
    __table_args__ = (UniqueConstraint("user_id", "role", name="uq_user_role"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    role: Mapped[str] = mapped_column(String(64))

    user: Mapped[User] = relationship(back_populates="roles")


class Hospital(Base):
    __tablename__ = "hospitals"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(255), unique=True)
    licence_number: Mapped[str] = mapped_column(String(128))
    address: Mapped[str] = mapped_column(String(512))
    latitude: Mapped[float] = mapped_column(Float)
    longitude: Mapped[float] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(32), default="active")
    licence_verified: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    licence_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    licence_notes: Mapped[str | None] = mapped_column(String(512), nullable=True)
    is_blood_centre: Mapped[bool] = mapped_column(Boolean, default=True)
    stock_confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    staff: Mapped[list[User]] = relationship(back_populates="hospital")
    units: Mapped[list[BloodUnit]] = relationship(back_populates="hospital")


class NetworkConfig(Base):
    __tablename__ = "network_config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    top_n_critical: Mapped[int] = mapped_column(Integer, default=5)
    top_n_default: Mapped[int] = mapped_column(Integer, default=3)
    radius_ladder_km: Mapped[str] = mapped_column(String(128), default="10,25,50,100")
    max_radius_km: Mapped[int] = mapped_column(Integer, default=100)
    timeout_critical_minutes: Mapped[int] = mapped_column(Integer, default=5)
    timeout_urgent_minutes: Mapped[int] = mapped_column(Integer, default=15)
    timeout_normal_minutes: Mapped[int] = mapped_column(Integer, default=45)
    hold_critical_minutes: Mapped[int] = mapped_column(Integer, default=20)
    hold_urgent_minutes: Mapped[int] = mapped_column(Integer, default=45)
    hold_normal_minutes: Mapped[int] = mapped_column(Integer, default=240)
    stale_stock_warning_hours: Mapped[int] = mapped_column(Integer, default=12)
    stale_stock_exclude_hours: Mapped[int] = mapped_column(Integer, default=72)
    donor_lead_time_hours: Mapped[int] = mapped_column(Integer, default=72)
    tracking_link_ttl_hours: Mapped[int] = mapped_column(Integer, default=72)
    hold_cutoff_before_needed_by_minutes: Mapped[int] = mapped_column(Integer, default=0)
    donor_invite_timeout_hours: Mapped[int] = mapped_column(Integer, default=24)
    donor_max_radius_km: Mapped[int] = mapped_column(Integer, default=50)
    temporary_deferral_days: Mapped[int] = mapped_column(Integer, default=90)
    donor_invites_per_unit: Mapped[int] = mapped_column(Integer, default=3, server_default="3")
    donor_max_invites_per_week: Mapped[int] = mapped_column(Integer, default=2, server_default="2")
    donor_min_age: Mapped[int] = mapped_column(Integer, default=18, server_default="18")
    donor_max_age: Mapped[int] = mapped_column(Integer, default=65, server_default="65")
    donor_min_weight_kg: Mapped[int] = mapped_column(Integer, default=50, server_default="50")
    donor_min_gap_days: Mapped[int] = mapped_column(Integer, default=90, server_default="90")


class BloodUnit(Base):
    __tablename__ = "blood_units"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    unit_code: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    hospital_id: Mapped[int] = mapped_column(ForeignKey("hospitals.id"))
    blood_group: Mapped[str] = mapped_column(String(8), index=True)
    component: Mapped[str] = mapped_column(String(32), index=True)
    expires_at: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(32), default="Available", index=True)
    donation_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    hospital: Mapped[Hospital] = relationship(back_populates="units")


class Request(Base):
    __tablename__ = "requests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    public_code: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    hospital_id: Mapped[int] = mapped_column(ForeignKey("hospitals.id"))
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    blood_group: Mapped[str] = mapped_column(String(8))
    component: Mapped[str] = mapped_column(String(32))
    units_required: Mapped[int] = mapped_column(Integer)
    priority: Mapped[str] = mapped_column(String(16))
    needed_by: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(64), default="Searching")
    current_radius_km: Mapped[int] = mapped_column(Integer, default=10)
    current_wave: Mapped[int] = mapped_column(Integer, default=0)
    remaining_shortage: Mapped[int] = mapped_column(Integer, default=0)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    patient_ref: Mapped[str | None] = mapped_column(String(128), nullable=True)
    contact_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    contact_phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    is_public_submission: Mapped[bool] = mapped_column(Boolean, default=False)
    status_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    fully_allocated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    family_calls: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    allow_compatible_substitution: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    hospital: Mapped[Hospital] = relationship()
    offers: Mapped[list[Offer]] = relationship(back_populates="request", cascade="all, delete-orphan")
    reservations: Mapped[list[Reservation]] = relationship(back_populates="request", cascade="all, delete-orphan")


class Offer(Base):
    __tablename__ = "offers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    request_id: Mapped[int] = mapped_column(ForeignKey("requests.id"), index=True)
    hospital_id: Mapped[int] = mapped_column(ForeignKey("hospitals.id"))
    wave: Mapped[int] = mapped_column(Integer)
    radius_km: Mapped[int] = mapped_column(Integer)
    units_requested: Mapped[int] = mapped_column(Integer)
    units_accepted: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(32), default="Open")
    reject_reason: Mapped[str | None] = mapped_column(String(512), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    request: Mapped[Request] = relationship(back_populates="offers")
    hospital: Mapped[Hospital] = relationship()


class Reservation(Base):
    __tablename__ = "reservations"
    # A unit may have many past reservations (released, expired) but only one live one.
    __table_args__ = (
        Index(
            "uq_reservations_live_unit",
            "unit_id",
            unique=True,
            postgresql_where=text("status IN ('Active', 'Committed')"),
            sqlite_where=text("status IN ('Active', 'Committed')"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    request_id: Mapped[int] = mapped_column(ForeignKey("requests.id"), index=True)
    unit_id: Mapped[int] = mapped_column(ForeignKey("blood_units.id"))
    hospital_id: Mapped[int] = mapped_column(ForeignKey("hospitals.id"))
    status: Mapped[str] = mapped_column(String(32), default="Active")
    hold_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    request: Mapped[Request] = relationship(back_populates="reservations")
    unit: Mapped[BloodUnit] = relationship()
    hospital: Mapped[Hospital] = relationship()
    transfer: Mapped[Transfer | None] = relationship(back_populates="reservation", uselist=False)


class Transfer(Base):
    __tablename__ = "transfers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    reservation_id: Mapped[int] = mapped_column(ForeignKey("reservations.id"), unique=True)
    from_hospital_id: Mapped[int] = mapped_column(ForeignKey("hospitals.id"))
    to_hospital_id: Mapped[int] = mapped_column(ForeignKey("hospitals.id"))
    status: Mapped[str] = mapped_column(String(32), default="Pending dispatch")
    dispatched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    reservation: Mapped[Reservation] = relationship(back_populates="transfer")


class Donor(Base):
    __tablename__ = "donors"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), unique=True)
    blood_group: Mapped[str] = mapped_column(String(8))
    home_pincode: Mapped[str] = mapped_column(String(16))
    age: Mapped[int | None] = mapped_column(Integer, nullable=True)
    weight_kg: Mapped[float | None] = mapped_column(Float, nullable=True)
    last_donation_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    available: Mapped[bool] = mapped_column(Boolean, default=True)
    consent: Mapped[bool] = mapped_column(Boolean, default=True)
    consent_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    consent_recorded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    user: Mapped[User] = relationship()


class DonorAlert(Base):
    __tablename__ = "donor_alerts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    request_id: Mapped[int] = mapped_column(ForeignKey("requests.id"))
    donor_id: Mapped[int] = mapped_column(ForeignKey("donors.id"))
    status: Mapped[str] = mapped_column(String(32), default="Invited")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Appointment(Base):
    __tablename__ = "donation_appointments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    donor_alert_id: Mapped[int] = mapped_column(ForeignKey("donor_alerts.id"))
    blood_centre_id: Mapped[int] = mapped_column(ForeignKey("hospitals.id"))
    slot_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(32), default="Booked")
    weight_kg: Mapped[float | None] = mapped_column(Float, nullable=True)
    systolic_bp: Mapped[int | None] = mapped_column(Integer, nullable=True)
    diastolic_bp: Mapped[int | None] = mapped_column(Integer, nullable=True)
    pulse_bpm: Mapped[int | None] = mapped_column(Integer, nullable=True)
    temperature_c: Mapped[float | None] = mapped_column(Float, nullable=True)


class DonorScreening(Base):
    __tablename__ = "donor_screenings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    appointment_id: Mapped[int] = mapped_column(ForeignKey("donation_appointments.id"), unique=True)
    questionnaire_complete: Mapped[bool] = mapped_column(Boolean, default=False)
    identity_verified: Mapped[bool] = mapped_column(Boolean, default=True)
    haemoglobin_g_dl: Mapped[float | None] = mapped_column(Float, nullable=True)
    decision: Mapped[str] = mapped_column(String(32))
    decided_by_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Donation(Base):
    __tablename__ = "donations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    appointment_id: Mapped[int] = mapped_column(ForeignKey("donation_appointments.id"))
    donor_id: Mapped[int] = mapped_column(ForeignKey("donors.id"))
    hospital_id: Mapped[int] = mapped_column(ForeignKey("hospitals.id"))
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class UnitTestResult(Base):
    __tablename__ = "unit_test_results"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    unit_id: Mapped[int] = mapped_column(ForeignKey("blood_units.id"))
    grouping_ok: Mapped[bool] = mapped_column(Boolean)
    infection_screen_ok: Mapped[bool] = mapped_column(Boolean)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    recorded_by_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TrackingLink(Base):
    __tablename__ = "tracking_links"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    request_id: Mapped[int] = mapped_column(ForeignKey("requests.id"))
    token_hash: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Notification(Base):
    __tablename__ = "notifications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    hospital_id: Mapped[int | None] = mapped_column(ForeignKey("hospitals.id"), nullable=True)
    title: Mapped[str] = mapped_column(String(255))
    body: Mapped[str] = mapped_column(Text)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    hospital_id: Mapped[int | None] = mapped_column(ForeignKey("hospitals.id"), nullable=True, index=True)
    action: Mapped[str] = mapped_column(String(128))
    entity_type: Mapped[str] = mapped_column(String(64))
    entity_id: Mapped[str] = mapped_column(String(64))
    meta_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ShareLink(Base):
    __tablename__ = "share_links"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    request_id: Mapped[int] = mapped_column(ForeignKey("requests.id"))
    token_hash: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Pledge(Base):
    __tablename__ = "pledges"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    share_link_id: Mapped[int] = mapped_column(ForeignKey("share_links.id"))
    name: Mapped[str] = mapped_column(String(128))
    contact_masked: Mapped[str] = mapped_column(String(64))
    contact_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    blood_group: Mapped[str | None] = mapped_column(String(8), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="pledged")
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    appointment_id: Mapped[int | None] = mapped_column(ForeignKey("donation_appointments.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class RequestDocument(Base):
    __tablename__ = "request_documents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    request_id: Mapped[int] = mapped_column(ForeignKey("requests.id"), index=True)
    original_name: Mapped[str] = mapped_column(String(255))
    stored_name: Mapped[str] = mapped_column(String(255), unique=True)
    content_type: Mapped[str] = mapped_column(String(128))
    size_bytes: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class EmergencyRelease(Base):
    __tablename__ = "emergency_releases"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    request_id: Mapped[int] = mapped_column(ForeignKey("requests.id"), unique=True)
    recorded_by_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    reason: Mapped[str] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class OtpChallenge(Base):
    __tablename__ = "otp_challenges"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(255), index=True)
    purpose: Mapped[str] = mapped_column(String(32))
    public_code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    code_hash: Mapped[str] = mapped_column(String(128))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
