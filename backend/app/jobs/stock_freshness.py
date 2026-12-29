"""Flag hospitals with stale stock confirmation (warning / exclude thresholds)."""

from datetime import datetime, timedelta, timezone

from app.core.enums import HospitalStatus
from app.db.session import SessionLocal
from app.models import Hospital, Notification
from app.notifications.email_stub import EmailNotificationService
from app.rules.donor_rules import as_utc
from app.services.config_service import get_or_create_config


def _already_warned(db, hospital_id: int, title: str, confirmed: datetime | None) -> bool:
    """One warning per stale period: a new confirmation starts a new period."""
    latest = (
        db.query(Notification)
        .filter(Notification.hospital_id == hospital_id, Notification.title == title)
        .order_by(Notification.created_at.desc())
        .first()
    )
    if latest is None:
        return False
    return confirmed is None or as_utc(latest.created_at) >= confirmed


def run_stock_freshness_warnings() -> int:
    db = SessionLocal()
    try:
        cfg = get_or_create_config(db)
        now = datetime.now(timezone.utc)
        warn_before = now - timedelta(hours=cfg.stale_stock_warning_hours)
        count = 0
        email = EmailNotificationService()
        hospitals = db.query(Hospital).filter(Hospital.status == HospitalStatus.ACTIVE.value).all()
        for h in hospitals:
            confirmed = h.stock_confirmed_at
            if confirmed is None:
                stale = True
            else:
                if confirmed.tzinfo is None:
                    confirmed = confirmed.replace(tzinfo=timezone.utc)
                stale = confirmed < warn_before
            if not stale:
                continue
            title = f"Stock freshness warning: {h.name}"
            body = (
                f"Stock not confirmed within {cfg.stale_stock_warning_hours}h. "
                f"Excluded from search after {cfg.stale_stock_exclude_hours}h."
            )
            if _already_warned(db, h.id, title, confirmed):
                continue
            db.add(Notification(hospital_id=h.id, title=title, body=body))
            email.notify(title=title, body=body, hospital_id=h.id)
            count += 1
        if count:
            db.commit()
        return count
    finally:
        db.close()
