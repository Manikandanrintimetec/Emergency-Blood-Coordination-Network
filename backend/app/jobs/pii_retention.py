"""DPDP PII retention job: scrubs contact PII on closed/expired requests past retention window."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.enums import RequestStatus
from app.db.session import SessionLocal
from app.models import Request
from app.rules.donor_rules import as_utc
from app.services.audit_service import log_action

_TERMINAL_STATUSES = (
    RequestStatus.CLOSED.value,
    RequestStatus.CANCELLED.value,
    RequestStatus.REJECTED.value,
    RequestStatus.EXPIRED.value,
)


def purge_expired_request_pii(db: Session, retention_days: int) -> int:
    cutoff = datetime.now(timezone.utc) - timedelta(days=max(1, retention_days))
    rows = (
        db.query(Request)
        .filter(
            Request.status.in_(_TERMINAL_STATUSES),
            or_(
                Request.contact_email.is_not(None),
                Request.contact_phone.is_not(None),
                Request.patient_ref.is_not(None),
            ),
        )
        .all()
    )
    purged = 0
    for req in rows:
        ended_at = as_utc(req.status_changed_at or req.created_at)
        if ended_at > cutoff:
            continue
        req.contact_email = None
        req.contact_phone = None
        req.patient_ref = None
        log_action(
            db,
            actor_id=None,
            action="request.dpdp.pii_purge",
            entity_type="request",
            entity_id=req.public_code,
            hospital_id=req.hospital_id,
        )
        purged += 1
    if purged:
        db.commit()
    return purged


def run_pii_retention() -> None:
    db = SessionLocal()
    try:
        purge_expired_request_pii(db, get_settings().pii_retention_days)
    finally:
        db.close()
