from datetime import date, datetime

from pydantic import BaseModel, Field, field_validator

from app.core.enums import BloodGroup, Component
from app.schemas.common import InputModel, ORMModel, ensure_not_past


class UnitCreate(InputModel):
    unit_code: str = Field(min_length=3, max_length=64)
    blood_group: BloodGroup
    component: Component
    expires_at: date

    check_expires_at = field_validator("expires_at")(ensure_not_past)


class UnitOut(ORMModel):
    id: int
    unit_code: str
    hospital_id: int
    blood_group: str
    component: str
    expires_at: date
    status: str


class FreshnessOut(BaseModel):
    hospital_id: int
    stock_confirmed_at: datetime | None
