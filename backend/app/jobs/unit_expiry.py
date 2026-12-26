"""Mark units past their expiry date. Reserved units reopen the request shortage."""

from datetime import date

from app.core.enums import ReservationStatus, UnitStatus
from app.db.session import SessionLocal
from app.models import BloodUnit, Request, Reservation
from app.services.escalation_service import start_hospital_search
from app.services.request_service import recount_shortage


def expire_overdue_units(db, today: date | None = None) -> int:
    today = today or date.today()
    units = (
        db.query(BloodUnit)
        .filter(
            BloodUnit.expires_at < today,
            BloodUnit.status.in_([UnitStatus.AVAILABLE.value, UnitStatus.RESERVED.value]),
        )
        .all()
    )
    touched: set[int] = set()
    for unit in units:
        was_reserved = unit.status == UnitStatus.RESERVED.value
        unit.status = UnitStatus.EXPIRED.value
        if not was_reserved:
            continue
        reservation = (
            db.query(Reservation)
            .filter(Reservation.unit_id == unit.id, Reservation.status == ReservationStatus.ACTIVE.value)
            .first()
        )
        if reservation:
            reservation.status = ReservationStatus.EXPIRED.value
            touched.add(reservation.request_id)
    for request_id in touched:
        req = db.query(Request).filter(Request.id == request_id).first()
        if not req:
            continue
        recount_shortage(db, req)
        if req.remaining_shortage > 0:
            start_hospital_search(db, req)
    if units:
        db.commit()
    return len(units)


def run_unit_expiry() -> int:
    db = SessionLocal()
    try:
        return expire_overdue_units(db)
    finally:
        db.close()
