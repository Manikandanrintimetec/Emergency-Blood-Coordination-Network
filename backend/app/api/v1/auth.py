from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session, joinedload

from app.core.deps import get_current_user
from app.core.security import verify_password
from app.db.session import get_db
from app.models import User
from app.schemas.auth import LoginRequest, LoginResponse, OtpRequest, OtpVerify, PasswordChange, UserOut
from app.services.account_service import change_password, issue_session_token
from app.services.otp_service import request_login_otp, verify_login_otp

router = APIRouter(prefix="/auth", tags=["auth"])


def _session(user: User) -> LoginResponse:
    return LoginResponse(
        token=issue_session_token(user),
        roles=[r.role for r in user.roles],
        user_id=user.id,
        full_name=user.full_name,
        hospital_id=user.hospital_id,
        hospital_name=user.hospital.name if user.hospital else None,
    )


@router.post("/login", response_model=LoginResponse)
def login(body: LoginRequest, db: Session = Depends(get_db)):
    user = (
        db.query(User)
        .options(joinedload(User.roles), joinedload(User.hospital))
        .filter(User.email == body.email.lower())
        .first()
    )
    if not user or not verify_password(body.password, user.hashed_password):
        raise HTTPException(401, "Invalid email or password")
    if not user.is_active:
        raise HTTPException(403, "This account is deactivated. Contact your administrator.")
    return _session(user)


@router.post("/otp/request")
def otp_request(body: OtpRequest, db: Session = Depends(get_db)):
    return request_login_otp(db, body.email)


@router.post("/otp/verify", response_model=LoginResponse)
def otp_verify(body: OtpVerify, db: Session = Depends(get_db)):
    return _session(verify_login_otp(db, body.email, body.code))


@router.post("/change-password", response_model=LoginResponse)
def update_password(body: PasswordChange, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return _session(change_password(db, user, body.current_password, body.new_password))


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)):
    return UserOut(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        hospital_id=user.hospital_id,
        roles=[r.role for r in user.roles],
    )
