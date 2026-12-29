"""Expire open requests whose needed-by time has passed. In-transit units continue."""

from datetime import datetime, timezone

from app.core.enums import OfferStatus, RequestStatus, ReservationStatus, UnitStatus
from app.db.session import SessionLocal
from app.models import Offer, Request, Reservation
from app.services.audit_service import log_action
from app.services.donor_outreach_service import close_open_invites
from app.services.status_service import set_request_status
from app.services.transfer_cleanup import fail_pending_transfer

_KEEP_OPEN = {
    RequestStatus.DISPATCHED.value,
    RequestStatus.RECEIVED.value,
    RequestStatus.CLOSED.value,
    RequestStatus.CANCELLED.value,
    RequestStatus.REJECTED.value,
    RequestStatus.EXPIRED.value,
}


def expire_overdue_requests(db) -> int:
    now = datetime.now(timezone.utc)
    rows = db.query(Request).filter(Request.status.notin_(list(_KEEP_OPEN))).all()
    count = 0
    for req in rows:
        needed = req.needed_by
        if needed.tzinfo is None:
            needed = needed.replace(tzinfo=timezone.utc)
        if needed > now:
            continue
        for reservation in db.query(Reservation).filter(
            Reservation.request_id == req.id,
            Reservation.status == ReservationStatus.ACTIVE.value,
        ):
            reservation.status = ReservationStatus.RELEASED.value
            if reservation.unit and reservation.unit.status == UnitStatus.RESERVED.value:
                reservation.unit.status = UnitStatus.AVAILABLE.value
            fail_pending_transfer(reservation)
        for offer in db.query(Offer).filter(Offer.request_id == req.id, Offer.status == OfferStatus.OPEN.value):
            offer.status = OfferStatus.CANCELLED.value
        close_open_invites(db, req.id)
        set_request_status(db, req, RequestStatus.EXPIRED.value)
        log_action(
            db,
            actor_id=None,
            action="request.expire",
            entity_type="request",
            entity_id=req.public_code,
            meta={"shortage": req.remaining_shortage},
            hospital_id=req.hospital_id,
        )
        count += 1
    if count:
        db.commit()
    return count


def run_request_expiry() -> int:
    db = SessionLocal()
    try:
        return expire_overdue_requests(db)
    finally:
        db.close()
