"""Release expired reservations and reopen shortage / search."""

from datetime import datetime, timezone

from app.core.enums import ReservationStatus, UnitStatus
from app.db.session import SessionLocal
from app.models import Reservation
from app.services.escalation_service import start_hospital_search
from app.services.request_service import recount_shortage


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
            touched.add(res.request_id)

        for rid in touched:
            from app.models import Request

            req = db.query(Request).filter(Request.id == rid).first()
            if not req:
                continue
            recount_shortage(db, req)
            if req.remaining_shortage > 0:
                start_hospital_search(db, req)

        if due:
            db.commit()
        return len(due)
    finally:
        db.close()
