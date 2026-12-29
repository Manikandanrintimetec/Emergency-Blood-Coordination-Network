from datetime import date, datetime, timezone

from pydantic import BaseModel, ConfigDict


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class InputModel(BaseModel):
    """Request bodies whose enum fields are stored as their plain string values."""

    model_config = ConfigDict(use_enum_values=True)


def ensure_future(value: datetime) -> datetime:
    aware = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if aware <= datetime.now(timezone.utc):
        raise ValueError("needed_by must be in the future")
    return value


def ensure_not_past(value: date) -> date:
    if value < date.today():
        raise ValueError("expires_at cannot be in the past")
    return value
