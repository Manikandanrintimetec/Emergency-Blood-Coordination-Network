from pydantic import BaseModel, Field

from app.schemas.common import ORMModel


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
