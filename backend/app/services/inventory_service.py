from datetime import date, datetime, timezone

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.enums import ReservationStatus, UnitStatus
from app.models import BloodUnit, Hospital, Reservation, User
from app.rules.matching import unit_is_offerable
from app.services.audit_service import log_action

# Manual stock changes only. Reservation, dispatch, receipt and clinical outcomes stay on their own paths.
_MANUAL_STATUS_CHANGES = {
    UnitStatus.AVAILABLE.value: {
        UnitStatus.QUARANTINED.value,
        UnitStatus.UNAVAILABLE.value,
        UnitStatus.DISCARDED.value,
    },
    UnitStatus.UNAVAILABLE.value: {
        UnitStatus.AVAILABLE.value,
        UnitStatus.QUARANTINED.value,
        UnitStatus.DISCARDED.value,
    },
    UnitStatus.QUARANTINED.value: {UnitStatus.DISCARDED.value},
}


def add_unit(
    db: Session,
    user: User,
    *,
    unit_code: str,
    blood_group: str,
    component: str,
    expires_at: date,
) -> BloodUnit:
    if not user.hospital_id:
        raise HTTPException(400, "User is not attached to a hospital")
    if db.query(BloodUnit).filter(BloodUnit.unit_code == unit_code).first():
        raise HTTPException(400, "Unit code already exists")
    unit = BloodUnit(
        unit_code=unit_code,
        hospital_id=user.hospital_id,
        blood_group=blood_group,
        component=component,
        expires_at=expires_at,
        status=UnitStatus.AVAILABLE.value,
    )
    db.add(unit)
    log_action(db, actor_id=user.id, action="unit.add", entity_type="blood_unit", entity_id=unit_code)
    db.commit()
    db.refresh(unit)
    return unit


def list_units(db: Session, hospital_id: int) -> list[BloodUnit]:
    return (
        db.query(BloodUnit)
        .filter(BloodUnit.hospital_id == hospital_id)
        .order_by(BloodUnit.expires_at.asc())
        .all()
    )


def confirm_freshness(db: Session, user: User) -> Hospital:
    if not user.hospital_id:
        raise HTTPException(400, "User is not attached to a hospital")
    hospital = db.query(Hospital).filter(Hospital.id == user.hospital_id).first()
    if not hospital:
        raise HTTPException(404, "Hospital not found")
    hospital.stock_confirmed_at = datetime.now(timezone.utc)
    log_action(
        db,
        actor_id=user.id,
        action="stock.confirm_freshness",
        entity_type="hospital",
        entity_id=hospital.id,
    )
    db.commit()
    db.refresh(hospital)
    return hospital


def _unit_for_hospital(db: Session, user: User, unit_code: str) -> BloodUnit:
    unit = db.query(BloodUnit).filter(BloodUnit.unit_code == unit_code).first()
    if not unit or unit.hospital_id != user.hospital_id:
        raise HTTPException(404, "Unit not found")
    return unit


def update_unit_status(db: Session, user: User, unit_code: str, status: str) -> BloodUnit:
    unit = _unit_for_hospital(db, user, unit_code)
    allowed = _MANUAL_STATUS_CHANGES.get(unit.status, set())
    if status not in allowed:
        raise HTTPException(400, "This unit status can only change through the reservation or transfer flow")
    live = (
        db.query(Reservation)
        .filter(
            Reservation.unit_id == unit.id,
            Reservation.status.in_([ReservationStatus.ACTIVE.value, ReservationStatus.COMMITTED.value]),
        )
        .first()
    )
    if live:
        raise HTTPException(400, "A reserved unit cannot change status here")
    unit.status = status
    log_action(
        db,
        actor_id=user.id,
        action="unit.status",
        entity_type="blood_unit",
        entity_id=unit_code,
        meta={"status": status},
    )
    db.commit()
    db.refresh(unit)
    return unit


def mark_used(db: Session, user: User, unit_code: str) -> BloodUnit:
    unit = _unit_for_hospital(db, user, unit_code)
    if unit.status != UnitStatus.RECEIVED.value:
        raise HTTPException(400, "Only a received unit can be marked used")
    unit.status = UnitStatus.USED.value
    log_action(db, actor_id=user.id, action="unit.used", entity_type="blood_unit", entity_id=unit_code)
    _close_request_when_units_settled(db, unit.id)
    db.commit()
    db.refresh(unit)
    return unit


def mark_returned(db: Session, user: User, unit_code: str) -> BloodUnit:
    from app.models import Reservation

    unit = _unit_for_hospital(db, user, unit_code)
    if unit.status != UnitStatus.RECEIVED.value:
        raise HTTPException(400, "Only a received unit can be marked returned")
    reservation = db.query(Reservation).filter(Reservation.unit_id == unit.id).first()
    unit.status = UnitStatus.RETURNED.value
    if reservation:
        unit.hospital_id = reservation.hospital_id
    log_action(db, actor_id=user.id, action="unit.returned", entity_type="blood_unit", entity_id=unit_code)
    _close_request_when_units_settled(db, unit.id)
    db.commit()
    db.refresh(unit)
    return unit


def _close_request_when_units_settled(db: Session, unit_id: int) -> None:
    from app.core.enums import RequestStatus, ReservationStatus
    from app.models import Reservation
    from app.services.request_service import get_request
    from app.services.status_service import set_request_status

    reservation = (
        db.query(Reservation)
        .filter(Reservation.unit_id == unit_id, Reservation.status == ReservationStatus.COMMITTED.value)
        .first()
    )
    if not reservation:
        return
    req = get_request(db, reservation.request_id)
    if req.status != RequestStatus.RECEIVED.value or req.remaining_shortage > 0:
        return
    settled = {UnitStatus.USED.value, UnitStatus.RETURNED.value}
    live = [
        row
        for row in req.reservations
        if row.status == ReservationStatus.COMMITTED.value and row.unit and row.unit.status not in settled
    ]
    if not live:
        set_request_status(db, req, RequestStatus.CLOSED.value)


def matching_available_units(
    db: Session,
    *,
    hospital_id: int,
    blood_group: str,
    component: str,
    limit: int | None = None,
    lock: bool = False,
) -> list[BloodUnit]:
    """Offerable units of one group and component, soonest expiry first. `lock` takes row locks for a reservation."""
    q = (
        db.query(BloodUnit)
        .filter(
            BloodUnit.hospital_id == hospital_id,
            BloodUnit.blood_group == blood_group,
            BloodUnit.component == component,
            BloodUnit.status == UnitStatus.AVAILABLE.value,
        )
        .order_by(BloodUnit.expires_at.asc())
    )
    if lock:
        q = q.with_for_update()
    units = [u for u in q.all() if unit_is_offerable(u)]
    if limit is not None:
        return units[:limit]
    return units
