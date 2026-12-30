"""Demo one-time codes for sign-in and family tracking. Codes are stored hashed."""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy.orm import Session, joinedload

from app.core.config import get_settings
from app.core.security import create_access_token, decode_token, password_stamp
from app.models import OtpChallenge, Request, User
from app.notifications.factory import build_notifier
from app.rules.donor_rules import as_utc
from app.services.account_service import issue_session_token
from app.services.audit_service import log_action

OTP_MINUTES = 10
MAX_ATTEMPTS = 5


def _hash_code(email: str, purpose: str, code: str) -> str:
    secret = get_settings().jwt_secret
    return hashlib.sha256(f"{secret}:{email}:{purpose}:{code}".encode()).hexdigest()


def _issue(db: Session, email: str, purpose: str, public_code: str | None = None) -> str:
    now = datetime.now(timezone.utc)
    for old in db.query(OtpChallenge).filter(
        OtpChallenge.email == email,
        OtpChallenge.purpose == purpose,
        OtpChallenge.consumed_at.is_(None),
    ):
        old.consumed_at = now
    code = f"{secrets.randbelow(1_000_000):06d}"
    db.add(
        OtpChallenge(
            email=email,
            purpose=purpose,
            public_code=public_code,
            code_hash=_hash_code(email, purpose, code),
            expires_at=now + timedelta(minutes=OTP_MINUTES),
        )
    )
    return code


def _consume(db: Session, email: str, purpose: str, code: str, public_code: str | None = None) -> None:
    challenge = (
        db.query(OtpChallenge)
        .filter(
            OtpChallenge.email == email,
            OtpChallenge.purpose == purpose,
            OtpChallenge.consumed_at.is_(None),
        )
        .order_by(OtpChallenge.id.desc())
        .first()
    )
    if not challenge:
        raise HTTPException(400, "Request a new code")
    if public_code and challenge.public_code != public_code:
        raise HTTPException(400, "Request a new code")
    if as_utc(challenge.expires_at) < datetime.now(timezone.utc):
        challenge.consumed_at = datetime.now(timezone.utc)
        db.commit()
        raise HTTPException(400, "This code has expired. Request a new one")
    challenge.attempts += 1
    if challenge.code_hash != _hash_code(email, purpose, code.strip()):
        if challenge.attempts >= MAX_ATTEMPTS:
            challenge.consumed_at = datetime.now(timezone.utc)
        db.commit()
        raise HTTPException(400, "That code is not valid")
    challenge.consumed_at = datetime.now(timezone.utc)


def request_login_otp(db: Session, email: str) -> dict:
    email = email.strip().lower()
    user = db.query(User).filter(User.email == email, User.is_active.is_(True)).first()
    payload = {"sent": True, "message": "If that account exists, a one-time code was issued."}
    if not user:
        return payload
    code = _issue(db, email, "login")
    build_notifier(db).notify(
        user_id=user.id,
        email=user.email,
        title="Your EBCN sign-in code",
        body=f"Your one-time code is {code}. It expires in {OTP_MINUTES} minutes.",
    )
    log_action(db, actor_id=user.id, action="auth.otp.request", entity_type="user", entity_id=user.id)
    db.commit()
    if get_settings().otp_demo_echo:
        payload["demo_code"] = code
    return payload


def verify_login_otp(db: Session, email: str, code: str) -> User:
    email = email.strip().lower()
    _consume(db, email, "login", code)
    user = (
        db.query(User)
        .options(joinedload(User.roles), joinedload(User.hospital))
        .filter(User.email == email, User.is_active.is_(True))
        .first()
    )
    if not user:
        db.commit()
        raise HTTPException(401, "Invalid email or code")
    log_action(db, actor_id=user.id, action="auth.otp.login", entity_type="user", entity_id=user.id)
    db.commit()
    db.refresh(user)
    return user


def request_family_otp(db: Session, public_code: str, email: str) -> dict:
    email = email.strip().lower()
    public_code = public_code.strip().upper()
    payload = {"sent": True, "message": "If that request and email match, a one-time code was issued."}
    req = db.query(Request).filter(Request.public_code == public_code).first()
    if not req or not req.contact_email or req.contact_email.strip().lower() != email:
        return payload
    code = _issue(db, email, "family_track", public_code)
    build_notifier(db).notify(
        email=email,
        title=f"{public_code} tracking code",
        body=f"Your family tracking code is {code}. It expires in {OTP_MINUTES} minutes.",
    )
    db.commit()
    if get_settings().otp_demo_echo:
        payload["demo_code"] = code
    return payload


def verify_family_otp(db: Session, public_code: str, email: str, code: str) -> Request:
    email = email.strip().lower()
    public_code = public_code.strip().upper()
    _consume(db, email, "family_track", code, public_code)
    req = db.query(Request).filter(Request.public_code == public_code).first()
    if not req or not req.contact_email or req.contact_email.strip().lower() != email:
        db.commit()
        raise HTTPException(404, "Request not found")
    db.commit()
    return req


def session_for(user: User) -> str:
    return issue_session_token(user)


def issue_mfa_challenge(db: Session, user: User) -> tuple[str, str | None]:
    code = _issue(db, user.email, "mfa")
    build_notifier(db).notify(
        user_id=user.id,
        email=user.email,
        title="Your EBCN verification code",
        body=f"Your two-factor authentication code is {code}. It expires in {OTP_MINUTES} minutes.",
    )
    log_action(db, actor_id=user.id, action="auth.mfa.challenge", entity_type="user", entity_id=user.id)
    db.commit()
    mfa_token = create_access_token(
        str(user.id),
        {"purpose": "mfa", "pwd": password_stamp(user.hashed_password)},
    )
    demo_code = code if get_settings().otp_demo_echo else None
    return mfa_token, demo_code


def verify_mfa_challenge(db: Session, mfa_token: str, code: str) -> User:
    try:
        payload = decode_token(mfa_token)
        if payload.get("purpose") != "mfa":
            raise HTTPException(401, "Invalid MFA challenge")
        user_id = int(payload["sub"])
    except (ValueError, KeyError, TypeError):
        raise HTTPException(401, "Invalid or expired MFA challenge")
    user = (
        db.query(User)
        .options(joinedload(User.roles), joinedload(User.hospital))
        .filter(User.id == user_id, User.is_active.is_(True))
        .first()
    )
    if not user or payload.get("pwd") != password_stamp(user.hashed_password):
        raise HTTPException(401, "Invalid or expired MFA challenge")
    _consume(db, user.email, "mfa", code)
    log_action(db, actor_id=user.id, action="auth.mfa.login", entity_type="user", entity_id=user.id)
    db.commit()
    db.refresh(user)
    return user
