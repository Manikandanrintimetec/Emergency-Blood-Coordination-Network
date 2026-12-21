from pydantic import BaseModel, Field, field_validator

from app.core.security import validate_password_strength
from app.schemas.common import ORMModel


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
    is_blood_centre: bool
    stock_confirmed_at: object | None = None


class HospitalStatusUpdate(BaseModel):
    status: str


class HospitalProfileUpdate(BaseModel):
    address: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    is_blood_centre: bool | None = None


class StaffCreate(BaseModel):
    email: str
    full_name: str
    password: str
    roles: list[str]

    @field_validator("password")
    @classmethod
    def password_is_strong(cls, value: str) -> str:
        return validate_password_strength(value)


class NetworkConfigUpdate(BaseModel):
    top_n_critical: int | None = None
    top_n_default: int | None = None
    radius_ladder_km: list[int] | None = None
    max_radius_km: int | None = None
    timeout_critical_minutes: int | None = None
    timeout_urgent_minutes: int | None = None
    timeout_normal_minutes: int | None = None
    hold_critical_minutes: int | None = None
    hold_urgent_minutes: int | None = None
    hold_normal_minutes: int | None = None
    stale_stock_warning_hours: int | None = None
    stale_stock_exclude_hours: int | None = None
    donor_lead_time_hours: int | None = None
    tracking_link_ttl_hours: int | None = None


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
