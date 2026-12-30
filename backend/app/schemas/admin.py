from typing import Annotated

from pydantic import BaseModel, Field, field_validator

from app.core.enums import HospitalStatus, RoleName
from app.core.security import validate_password_strength
from app.schemas.common import InputModel, ORMModel


class HospitalCreate(BaseModel):
    name: str
    licence_number: str
    address: str
    latitude: float
    longitude: float
    is_blood_centre: bool = True


class HospitalOut(ORMModel):
    id: int
    name: str
    licence_number: str
    address: str
    latitude: float
    longitude: float
    status: str
    licence_verified: bool = False
    licence_verified_at: object | None = None
    licence_notes: str | None = None
    is_blood_centre: bool
    stock_confirmed_at: object | None = None


class LicenceVerifyRequest(InputModel):
    verified: bool | None = None
    notes: str | None = Field(default=None, max_length=512)
    auto_check: bool = False


class HospitalStatusUpdate(InputModel):
    status: HospitalStatus


class HospitalProfileUpdate(BaseModel):
    address: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    is_blood_centre: bool | None = None


class TrackingLinkReplace(InputModel):
    public_code: str = Field(min_length=3, max_length=32)


class StaffCreate(InputModel):
    email: str = Field(min_length=3, max_length=255, pattern=r"^\s*[^@\s]+@[^@\s]+\s*$")
    full_name: str = Field(min_length=1, max_length=255)
    password: str
    roles: list[RoleName] = Field(min_length=1)

    @field_validator("password")
    @classmethod
    def password_is_strong(cls, value: str) -> str:
        return validate_password_strength(value)


class StaffUpdate(InputModel):
    roles: list[RoleName] | None = Field(default=None, min_length=1)
    is_active: bool | None = None


class StaffOut(BaseModel):
    id: int
    email: str
    full_name: str
    hospital_id: int | None
    roles: list[str]
    is_active: bool


PositiveInt = Annotated[int, Field(ge=1)]


class NetworkConfigUpdate(BaseModel):
    top_n_critical: PositiveInt | None = None
    top_n_default: PositiveInt | None = None
    radius_ladder_km: list[PositiveInt] | None = Field(default=None, min_length=1)
    max_radius_km: PositiveInt | None = None
    timeout_critical_minutes: PositiveInt | None = None
    timeout_urgent_minutes: PositiveInt | None = None
    timeout_normal_minutes: PositiveInt | None = None
    hold_critical_minutes: PositiveInt | None = None
    hold_urgent_minutes: PositiveInt | None = None
    hold_normal_minutes: PositiveInt | None = None
    stale_stock_warning_hours: PositiveInt | None = None
    stale_stock_exclude_hours: PositiveInt | None = None
    donor_lead_time_hours: PositiveInt | None = None
    tracking_link_ttl_hours: PositiveInt | None = None
    hold_cutoff_before_needed_by_minutes: int | None = Field(default=None, ge=0)
    donor_invite_timeout_hours: PositiveInt | None = None
    donor_max_radius_km: PositiveInt | None = None
    temporary_deferral_days: PositiveInt | None = None
    donor_invites_per_unit: int | None = Field(default=None, ge=1, le=10)
    donor_max_invites_per_week: int | None = Field(default=None, ge=1, le=10)
    donor_min_age: int | None = Field(default=None, ge=18, le=100)
    donor_max_age: int | None = Field(default=None, ge=18, le=100)
    donor_min_weight_kg: int | None = Field(default=None, ge=30, le=200)
    donor_min_gap_days: int | None = Field(default=None, ge=1, le=365)


class NetworkConfigOut(ORMModel):
    top_n_critical: int
    top_n_default: int
    radius_ladder_km: str
    max_radius_km: int
    timeout_critical_minutes: int
    timeout_urgent_minutes: int
    timeout_normal_minutes: int
    hold_critical_minutes: int
    hold_urgent_minutes: int
    hold_normal_minutes: int
    stale_stock_warning_hours: int
    stale_stock_exclude_hours: int
    donor_lead_time_hours: int
    tracking_link_ttl_hours: int
    hold_cutoff_before_needed_by_minutes: int
    donor_invite_timeout_hours: int
    donor_max_radius_km: int
    temporary_deferral_days: int
    donor_invites_per_unit: int
    donor_max_invites_per_week: int
    donor_min_age: int
    donor_max_age: int
    donor_min_weight_kg: int
    donor_min_gap_days: int
