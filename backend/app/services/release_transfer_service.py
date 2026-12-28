from __future__ import annotations

import json
from datetime import date, datetime, timezone

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.enums import (
    ALLOCATED_RESERVATION_STATUSES,
    RequestStatus,
    ReservationStatus,
    TransferStatus,
    UnitStatus,
)
from app.models import AuditLog, Request, Reservation, Transfer, User
from app.services.audit_service import log_action
from app.services.request_service import get_request, resume_fulfilment
from app.services.status_service import set_request_status

_FINAL_AFTER_CROSSMATCH = {
    "available": UnitStatus.AVAILABLE.value,
    "quarantined": UnitStatus.QUARANTINED.value,
    "discarded": UnitStatus.DISCARDED.value,
}

RELEASED_FOR_DISPATCH = {RequestStatus.RELEASED_FOR_DISPATCH.value, RequestStatus.DISPATCHED.value}

_RESERVING_ACTIONS = ("request.reserve_unit", "offer.accept", "public_request.verify")


def _meta(row: AuditLog) -> dict:
    return json.loads(row.meta_json) if row.meta_json else {}


def _reserved_live_unit(row: AuditLog, req: Request, live_units: set[str]) -> bool:
    meta = _meta(row)
    if row.action == "offer.accept":
        return meta.get("request") == req.public_code and bool(live_units & set(meta.get("units", [])))
    if row.entity_id != req.public_code:
        return False
    if row.action == "public_request.verify":
        return meta.get("own_reserved", 0) > 0
    return "unit" not in meta or meta["unit"] in live_units


def _same_person_reasons(db: Session, user: User, req: Request) -> list[str]:
    """Earlier steps on this request that the approving medical officer also carried out."""
    live_units = {
        r.unit.unit_code for r in req.reservations if r.status in ALLOCATED_RESERVATION_STATUSES and r.unit
    }
    rows = (
        db.query(AuditLog)
        .filter(
            AuditLog.actor_id == user.id,
            AuditLog.action.in_((*_RESERVING_ACTIONS, "unit.test_clearance")),
        )
        .all()
    )
    clearances = [row for row in rows if row.action == "unit.test_clearance" and row.entity_id in live_units]
    reserved = any(_reserved_live_unit(row, req, live_units) for row in rows if row.action in _RESERVING_ACTIONS)
    reserved = reserved or any(
        _meta(row).get("reserved") and _meta(row).get("request_id") == req.id for row in clearances
    )
    reasons = []
    if req.created_by_id == user.id:
        reasons.append("created_request")
    if reserved:
        reasons.append("reserved_unit")
    if clearances:
        reasons.append("cleared_unit")
    return reasons


def approve_clinical_release(db: Session, user: User, request_id: int) -> dict:
    req = get_request(db, request_id)
    if req.hospital_id != user.hospital_id:
        raise HTTPException(403, "Not your hospital request")
    if req.remaining_shortage > 0:
        raise HTTPException(400, "Cannot release while shortage remains")
    if req.status != RequestStatus.AWAITING_CLINICAL_RELEASE.value:
        raise HTTPException(400, f"Clinical release is not available while the request is {req.status}")
    active = [r for r in req.reservations if r.status == ReservationStatus.ACTIVE.value]
    if not active:
        raise HTTPException(400, "No active reservations to release")
    set_request_status(db, req, RequestStatus.RELEASED_FOR_DISPATCH.value)
    for reservation in active:
        if reservation.hospital_id == req.hospital_id:
            reservation.status = ReservationStatus.COMMITTED.value
            reservation.unit.status = UnitStatus.RECEIVED.value
    reasons = _same_person_reasons(db, user, req)
    same_person = bool(reasons)
    log_action(
        db,
        actor_id=user.id,
        action="clinical_release.approve",
        entity_type="request",
        entity_id=req.public_code,
        meta={"same_person_accept_and_release": same_person, "same_person_reasons": reasons},
    )
    pending_remote = (
        db.query(Transfer)
        .join(Reservation)
        .filter(
            Reservation.request_id == req.id,
            Transfer.status == TransferStatus.PENDING_DISPATCH.value,
        )
        .count()
    )
    if pending_remote == 0:
        set_request_status(db, req, RequestStatus.RECEIVED.value)
    db.commit()
    return {
        "request_id": req.id,
        "status": req.status,
        "pending_dispatches": pending_remote,
        "same_person_accept_and_release": same_person,
        "same_person_reasons": reasons,
    }


def dispatch_transfer(db: Session, user: User, transfer_id: int) -> Transfer:
    transfer = db.query(Transfer).filter(Transfer.id == transfer_id).first()
    if not transfer:
        raise HTTPException(404, "Transfer not found")
    if transfer.from_hospital_id != user.hospital_id:
        raise HTTPException(403, "Not your hospital transfer")
    if transfer.status != TransferStatus.PENDING_DISPATCH.value:
        raise HTTPException(400, f"Transfer is {transfer.status}")
    if transfer.reservation.request.status not in RELEASED_FOR_DISPATCH:
        raise HTTPException(400, "The medical officer must approve clinical release before dispatch")
    transfer.status = TransferStatus.DISPATCHED.value
    transfer.dispatched_at = datetime.now(timezone.utc)
    transfer.reservation.status = ReservationStatus.COMMITTED.value
    transfer.reservation.unit.status = UnitStatus.DISPATCHED.value
    set_request_status(db, transfer.reservation.request, RequestStatus.DISPATCHED.value)
    log_action(db, actor_id=user.id, action="transfer.dispatch", entity_type="transfer", entity_id=transfer.id)
    db.commit()
    db.refresh(transfer)
    return transfer


def receive_transfer(db: Session, user: User, transfer_id: int) -> Transfer:
    transfer = db.query(Transfer).filter(Transfer.id == transfer_id).first()
    if not transfer:
        raise HTTPException(404, "Transfer not found")
    if transfer.to_hospital_id != user.hospital_id:
        raise HTTPException(403, "Not your hospital transfer")
    if transfer.status != TransferStatus.DISPATCHED.value:
        raise HTTPException(400, f"Transfer is {transfer.status}")
    unit = transfer.reservation.unit
    req = transfer.reservation.request
    if unit.expires_at < date.today():
        unit.status = UnitStatus.QUARANTINED.value
        transfer.status = TransferStatus.FAILED.value
        transfer.reservation.status = ReservationStatus.RELEASED.value
        resume_fulfilment(db, req)
        log_action(
            db,
            actor_id=user.id,
            action="transfer.receive_expired",
            entity_type="transfer",
            entity_id=transfer.id,
        )
        db.commit()
        db.refresh(transfer)
        return transfer

    transfer.status = TransferStatus.RECEIVED.value
    transfer.received_at = datetime.now(timezone.utc)
    unit.status = UnitStatus.RECEIVED.value
    unit.hospital_id = transfer.to_hospital_id
    remaining = (
        db.query(Transfer)
        .join(Reservation)
        .filter(
            Reservation.request_id == req.id,
            Transfer.status.notin_([TransferStatus.RECEIVED.value, TransferStatus.FAILED.value]),
        )
        .count()
    )
    if remaining == 0 and req.remaining_shortage == 0:
        set_request_status(db, req, RequestStatus.RECEIVED.value)
    log_action(db, actor_id=user.id, action="transfer.receive", entity_type="transfer", entity_id=transfer.id)
    db.commit()
    db.refresh(transfer)
    return transfer


def crossmatch_fail(
    db: Session,
    user: User,
    reservation_id: int,
    disposition: str = "available",
) -> dict:
    reservation = db.query(Reservation).filter(Reservation.id == reservation_id).first()
    if not reservation:
        raise HTTPException(404, "Reservation not found")
    req = reservation.request
    if req.hospital_id != user.hospital_id:
        raise HTTPException(403, "Not your hospital request")
    if reservation.status != ReservationStatus.COMMITTED.value:
        raise HTTPException(400, f"Reservation is {reservation.status}")
    if reservation.unit.status != UnitStatus.RECEIVED.value:
        raise HTTPException(400, "Crossmatch runs after the unit is received")
    final = _FINAL_AFTER_CROSSMATCH.get(disposition)
    if not final:
        raise HTTPException(400, "Disposition must be available, quarantined, or discarded")
    if final == UnitStatus.AVAILABLE.value and reservation.unit.expires_at < date.today():
        final = UnitStatus.QUARANTINED.value
    reservation.unit.status = UnitStatus.CROSSMATCH_FAILED.value
    db.flush()
    reservation.unit.status = final
    reservation.unit.hospital_id = reservation.hospital_id
    reservation.status = ReservationStatus.RELEASED.value
    if reservation.transfer:
        reservation.transfer.status = TransferStatus.FAILED.value
    resume_fulfilment(db, req)
    log_action(
        db,
        actor_id=user.id,
        action="crossmatch.fail",
        entity_type="reservation",
        entity_id=reservation.id,
        meta={"disposition": final},
    )
    db.commit()
    return {"request_id": req.id, "remaining_shortage": req.remaining_shortage, "unit_status": final}
