from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session, joinedload

from app.core.deps import get_current_user
from app.core.security import verify_password
from app.db.session import get_db
from app.models import User
from app.schemas.auth import LoginRequest, LoginResponse, MfaVerify, OtpRequest, OtpVerify, PasswordChange, UserOut
from app.services.account_service import change_password, issue_session_token
from app.services.audit_service import log_action
from app.services.otp_service import issue_mfa_challenge, request_login_otp, verify_login_otp, verify_mfa_challenge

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
    if user.mfa_enabled:
        mfa_token, demo_code = issue_mfa_challenge(db, user)
        return LoginResponse(
            token="",
            roles=[],
            user_id=user.id,
            full_name=user.full_name,
            hospital_id=user.hospital_id,
            hospital_name=user.hospital.name if user.hospital else None,
            mfa_required=True,
            mfa_token=mfa_token,
            demo_mfa_code=demo_code,
        )
    return _session(user)


@router.post("/mfa/verify", response_model=LoginResponse)
def mfa_verify(body: MfaVerify, db: Session = Depends(get_db)):
    return _session(verify_mfa_challenge(db, body.mfa_token, body.code))


@router.post("/mfa/enable", response_model=UserOut)
def mfa_enable(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    user.mfa_enabled = True
    log_action(db, actor_id=user.id, action="auth.mfa.enable", entity_type="user", entity_id=user.id)
    db.commit()
    db.refresh(user)
    return UserOut(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        hospital_id=user.hospital_id,
        roles=[r.role for r in user.roles],
        mfa_enabled=bool(user.mfa_enabled),
    )


@router.post("/mfa/disable", response_model=UserOut)
def mfa_disable(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    user.mfa_enabled = False
    log_action(db, actor_id=user.id, action="auth.mfa.disable", entity_type="user", entity_id=user.id)
    db.commit()
    db.refresh(user)
    return UserOut(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        hospital_id=user.hospital_id,
        roles=[r.role for r in user.roles],
        mfa_enabled=bool(user.mfa_enabled),
    )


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
        mfa_enabled=bool(user.mfa_enabled),
    )
