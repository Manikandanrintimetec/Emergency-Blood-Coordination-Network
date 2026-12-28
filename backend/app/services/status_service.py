from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.core.enums import RequestStatus
from app.models import Request
from app.notifications.factory import build_notifier


def set_request_status(db: Session, req: Request, status: str) -> None:
    if req.status == status:
        return
    req.status = status
    req.status_changed_at = datetime.now(timezone.utc)
    if status == RequestStatus.AWAITING_CLINICAL_RELEASE.value and req.fully_allocated_at is None:
        req.fully_allocated_at = req.status_changed_at
    _notify_family(db, req)


def _notify_family(db: Session, req: Request) -> None:
    allocated = req.units_required - req.remaining_shortage
    body = f"Status: {req.status}. {allocated} of {req.units_required} units allocated."
    notifier = build_notifier(db)
    if req.contact_email or req.contact_phone:
        notifier.notify(
            title=f"{req.public_code} update",
            body=body,
            email=req.contact_email,
            hospital_id=req.hospital_id,
            phone=req.contact_phone,
        )
        return
    if req.is_public_submission or req.status:
        notifier.notify(
            hospital_id=req.hospital_id,
            title=f"{req.public_code} family status",
            body=body,
        )
