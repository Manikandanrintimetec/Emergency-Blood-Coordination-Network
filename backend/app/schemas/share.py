from datetime import datetime

from pydantic import Field, field_validator

from app.core.enums import BloodGroup, PledgeStatus
from app.schemas.common import InputModel


class PledgeCreate(InputModel):
    name: str = Field(min_length=1, max_length=128)
    contact: str = Field(min_length=1, max_length=32)
    blood_group: BloodGroup | None = None
    consent: bool = True

    @field_validator("name", "contact")
    @classmethod
    def not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("This field is required")
        return value


class PledgePatch(InputModel):
    status: PledgeStatus
    notes: str | None = Field(default=None, max_length=1000)
    slot_at: datetime | None = None
    blood_centre_id: int | None = None


class PledgeReschedule(InputModel):
    slot_at: datetime
    blood_centre_id: int | None = None
