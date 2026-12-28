from pydantic import BaseModel, Field, field_validator

from app.core.security import validate_password_strength
from app.schemas.common import ORMModel


class PasswordReset(BaseModel):
    new_password: str = Field(max_length=72)

    check_password = field_validator("new_password")(validate_password_strength)


class PasswordChange(PasswordReset):
    current_password: str = Field(min_length=1, max_length=256)


class LoginRequest(BaseModel):
    email: str
    password: str = Field(min_length=1)


class LoginResponse(BaseModel):
    token: str
    roles: list[str]
    user_id: int
    full_name: str
    hospital_id: int | None = None
    hospital_name: str | None = None


class UserOut(ORMModel):
    id: int
    email: str
    full_name: str
    hospital_id: int | None
    roles: list[str]
