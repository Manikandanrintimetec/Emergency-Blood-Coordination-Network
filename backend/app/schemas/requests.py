from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from app.core.enums import BloodGroup, Component, Priority
from app.schemas.common import InputModel, ORMModel, ensure_future


class RequestCreate(InputModel):
    blood_group: BloodGroup
    component: Component
    units_required: int = Field(ge=1, le=50)
    priority: Priority = Priority.NORMAL
    needed_by: datetime
    notes: str | None = Field(default=None, max_length=2000)
    patient_ref: str | None = Field(default=None, max_length=128)

    check_needed_by = field_validator("needed_by")(ensure_future)


class OfferOut(ORMModel):
    id: int
    request_id: int
    hospital_id: int
    hospital_name: str | None = None
    wave: int
    radius_km: int
    units_requested: int
    units_accepted: int
    status: str
    reject_reason: str | None = None
    expires_at: datetime


class ReservationOut(ORMModel):
    id: int
    unit_id: int
    unit_code: str | None = None
    hospital_id: int
    hospital_name: str | None = None
    status: str
    unit_status: str | None = None
    hold_expires_at: datetime


class RequestOut(ORMModel):
    id: int
    public_code: str
    hospital_id: int
    hospital_name: str | None = None
    blood_group: str
    component: str
    units_required: int
    priority: str
    needed_by: datetime
    status: str
    current_radius_km: int
    current_wave: int
    remaining_shortage: int
    hospital_reserved: int = 0
    donor_units_reserved: int = 0
    donor_units_in_testing: int = 0
    donors_invited: int = 0
    donors_booked: int = 0
    notes: str | None = None
    tracking_link_active: bool = False
    family_calls: int = 0
    allow_compatible_substitution: bool = False
    document_name: str | None = None
    emergency_reason: str | None = None
    offers: list[OfferOut] = []
    reservations: list[ReservationOut] = []


class EmergencyProtocolCreate(InputModel):
    reason: str = Field(min_length=3, max_length=500)


class ReservationCreate(InputModel):
    unit_code: str = Field(min_length=3, max_length=64)


class OfferAccept(BaseModel):
    unit_codes: list[str] = Field(min_length=1)


class OfferReject(BaseModel):
    reason: str = Field(default="No matching stock", min_length=3, max_length=500)
