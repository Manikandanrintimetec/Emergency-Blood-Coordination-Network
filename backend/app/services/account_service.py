"""Sign-in sessions and password changes."""

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.security import create_access_token, hash_password, password_stamp, verify_password
from app.models import User
from app.services.audit_service import log_action


def issue_session_token(user: User) -> str:
    roles = [r.role for r in user.roles]
    return create_access_token(str(user.id), {"roles": roles, "pwd": password_stamp(user.hashed_password)})


def change_password(db: Session, user: User, current_password: str, new_password: str) -> User:
    if not verify_password(current_password, user.hashed_password):
        raise HTTPException(400, "Current password is incorrect")
    if current_password == new_password:
        raise HTTPException(400, "Choose a password different from the current one")
    user.hashed_password = hash_password(new_password)
    log_action(db, actor_id=user.id, action="account.password.change", entity_type="user", entity_id=user.id)
    db.commit()
    db.refresh(user)
    return user
