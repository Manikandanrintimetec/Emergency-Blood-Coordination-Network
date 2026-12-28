"""Remind donors about open invitations and expire invitations that were not answered in time."""

from datetime import datetime, timedelta, timezone

from app.core.enums import DonorAlertStatus, RequestStatus
from app.db.session import SessionLocal
from app.models import Donor, DonorAlert, Notification, Request
from app.notifications.factory import build_notifier
from app.services.audit_service import log_action
from app.services.config_service import get_or_create_config
from app.services.donor_outreach_service import maybe_next_donor_wave

_CLOSED = {
    RequestStatus.CLOSED.value,
    RequestStatus.CANCELLED.value,
    RequestStatus.REJECTED.value,
    RequestStatus.EXPIRED.value,
}


def run_donor_invite_maintenance(db=None) -> int:
    own = db is None
    db = db or SessionLocal()
    try:
        cfg = get_or_create_config(db)
        now = datetime.now(timezone.utc)
        timeout = timedelta(hours=cfg.donor_invite_timeout_hours)
        remind_after = timedelta(hours=max(cfg.donor_invite_timeout_hours / 2, 1))
        changed = 0
        alerts = db.query(DonorAlert).filter(DonorAlert.status == DonorAlertStatus.INVITED.value).all()
        notifier = build_notifier(db)
        for alert in alerts:
            created = alert.created_at
            if created.tzinfo is None:
                created = created.replace(tzinfo=timezone.utc)
            req = db.query(Request).filter(Request.id == alert.request_id).first()
            donor = db.query(Donor).filter(Donor.id == alert.donor_id).first()
            if not req or req.status in _CLOSED or req.remaining_shortage <= 0 or now - created >= timeout:
                alert.status = DonorAlertStatus.EXPIRED.value
                log_action(
                    db,
                    actor_id=None,
                    action="donor.alert.expire",
                    entity_type="donor_alert",
                    entity_id=alert.id,
                    meta={"request": req.public_code} if req else None,
                    hospital_id=req.hospital_id if req else None,
                )
                changed += 1
                if req and req.status not in _CLOSED and req.remaining_shortage > 0:
                    maybe_next_donor_wave(db, req)
                continue
            if donor and now - created >= remind_after:
                title = f"Donation reminder {alert.id}"
                already = (
                    db.query(Notification)
                    .filter(Notification.user_id == donor.user_id, Notification.title == title)
                    .first()
                )
                if not already:
                    notifier.notify(
                        user_id=donor.user_id,
                        title=title,
                        body=f"Invitation for {req.public_code} is still open. A booking is not stock.",
                    )
                    changed += 1
        if changed:
            db.commit()
        return changed
    finally:
        if own:
            db.close()
