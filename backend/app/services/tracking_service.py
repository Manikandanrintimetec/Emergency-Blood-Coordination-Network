"""Family tracking links. The raw token is returned once; only the hash is stored."""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.models import TrackingLink
from app.services.config_service import get_or_create_config


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def find_by_token(db: Session, token: str) -> TrackingLink | None:
    return db.query(TrackingLink).filter(TrackingLink.token_hash == hash_token(token)).first()


def active_tracking_link(db: Session, request_id: int) -> TrackingLink | None:
    now = datetime.now(timezone.utc)
    links = (
        db.query(TrackingLink)
        .filter(TrackingLink.request_id == request_id, TrackingLink.revoked_at.is_(None))
        .all()
    )
    for link in links:
        exp = link.expires_at if link.expires_at.tzinfo else link.expires_at.replace(tzinfo=timezone.utc)
        if exp >= now:
            return link
    return None


def issue_tracking_link(db: Session, request_id: int) -> str:
    cfg = get_or_create_config(db)
    raw = secrets.token_urlsafe(24)
    db.add(
        TrackingLink(
            request_id=request_id,
            token_hash=hash_token(raw),
            expires_at=datetime.now(timezone.utc) + timedelta(hours=cfg.tracking_link_ttl_hours),
        )
    )
    db.flush()
    return raw


def revoke_active_links(db: Session, request_id: int) -> int:
    now = datetime.now(timezone.utc)
    links = (
        db.query(TrackingLink)
        .filter(TrackingLink.request_id == request_id, TrackingLink.revoked_at.is_(None))
        .all()
    )
    for link in links:
        link.revoked_at = now
    return len(links)
