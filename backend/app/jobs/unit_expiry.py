"""Mark units past their expiry date. Reserved units reopen the request shortage."""

from datetime import date

from app.core.enums import ReservationStatus, UnitStatus
from app.db.session import SessionLocal
from app.models import BloodUnit, Request, Reservation
from app.services.audit_service import log_action
from app.services.request_service import resume_fulfilment
from app.services.transfer_cleanup import fail_pending_transfer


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
        log_action(
            db,
            actor_id=None,
            action="unit.expire",
            entity_type="blood_unit",
            entity_id=unit.unit_code,
            meta={"expires_at": unit.expires_at.isoformat()},
            hospital_id=unit.hospital_id,
        )
        if not was_reserved:
            continue
        reservation = (
            db.query(Reservation)
            .filter(Reservation.unit_id == unit.id, Reservation.status == ReservationStatus.ACTIVE.value)
            .first()
        )
        if reservation:
            reservation.status = ReservationStatus.EXPIRED.value
            fail_pending_transfer(reservation)
            log_action(
                db,
                actor_id=None,
                action="reservation.expire",
                entity_type="reservation",
                entity_id=reservation.id,
                meta={"request": reservation.request.public_code, "unit": unit.unit_code, "reason": "Unit expired"},
                hospital_id=reservation.request.hospital_id,
            )
            touched.add(reservation.request_id)
    for request_id in touched:
        req = db.query(Request).filter(Request.id == request_id).first()
        if not req:
            continue
        resume_fulfilment(db, req)
    if units:
        db.commit()
    return len(units)


def run_unit_expiry() -> int:
    db = SessionLocal()
    try:
        return expire_overdue_units(db)
    finally:
        db.close()
