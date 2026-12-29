"""Release expired reservations and reopen shortage / search."""

from datetime import datetime, timezone

from app.core.enums import ReservationStatus, UnitStatus
from app.db.session import SessionLocal
from app.models import Request, Reservation
from app.services.audit_service import log_action
from app.services.request_service import resume_fulfilment
from app.services.transfer_cleanup import fail_pending_transfer


def run_reservation_expiry() -> int:
    db = SessionLocal()
    try:
        now = datetime.now(timezone.utc)
        due = (
            db.query(Reservation)
            .filter(
                Reservation.status == ReservationStatus.ACTIVE.value,
                Reservation.hold_expires_at <= now,
            )
            .all()
        )
        touched: set[int] = set()
        for res in due:
            res.status = ReservationStatus.EXPIRED.value
            if res.unit and res.unit.status == UnitStatus.RESERVED.value:
                # Unit past expiry date while reserved → mark Expired; else return Available
                if res.unit.expires_at < now.date():
                    res.unit.status = UnitStatus.EXPIRED.value
                else:
                    res.unit.status = UnitStatus.AVAILABLE.value
            fail_pending_transfer(res)
            log_action(
                db,
                actor_id=None,
                action="reservation.expire",
                entity_type="reservation",
                entity_id=res.id,
                meta={"request": res.request.public_code, "unit": res.unit.unit_code if res.unit else None},
                hospital_id=res.request.hospital_id,
            )
            touched.add(res.request_id)

        for rid in touched:
            req = db.query(Request).filter(Request.id == rid).first()
            if not req:
                continue
            resume_fulfilment(db, req)

        if due:
            db.commit()
        return len(due)
    finally:
        db.close()
