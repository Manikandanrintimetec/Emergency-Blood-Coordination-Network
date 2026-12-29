from __future__ import annotations

from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.core.enums import (
    ALLOCATED_RESERVATION_STATUSES,
    HospitalStatus,
    OfferStatus,
    RequestStatus,
    ReservationStatus,
    UnitStatus,
)
from app.models import Hospital, Offer, Request, Reservation, User
from app.notifications.factory import build_notifier
from app.rules.compatibility import allowed_groups
from app.rules.donor_rules import request_is_open
from app.rules.holds import hold_deadline
from app.services.audit_service import log_action
from app.services.config_service import get_or_create_config, hospital_stock_is_fresh
from app.services.donor_outreach_service import close_open_invites
from app.services.escalation_service import cancel_open_offers
from app.services.fulfilment_orchestrator import start_fulfilment
from app.services.inventory_service import matching_available_units
from app.services.status_service import set_request_status
from app.services.transfer_cleanup import fail_pending_transfer


def _public_code(db: Session) -> str:
    n = db.query(Request).count() + 1
    return f"REQ-{1000 + n}"


def reserve_own_stock(db: Session, req: Request) -> int:
    """Hospital-first step: reserve the requesting hospital's own matching units and set the shortage and status.

    Shared by staff-created requests and verified family requests so both follow the same rule.
    Returns how many units were reserved.
    """
    cfg = get_or_create_config(db)
    own = []
    if hospital_stock_is_fresh(db, req.hospital_id):
        own = matching_available_units(
            db,
            hospital_id=req.hospital_id,
            blood_group=req.blood_group,
            component=req.component,
            limit=req.units_required,
            lock=True,
            allowed_groups=allowed_groups(req.blood_group, req.component, bool(req.allow_compatible_substitution)),
        )
    hold_until = hold_deadline(req.priority, cfg, req.needed_by)
    for unit in own:
        unit.status = UnitStatus.RESERVED.value
        db.add(
            Reservation(
                request_id=req.id,
                unit_id=unit.id,
                hospital_id=req.hospital_id,
                status=ReservationStatus.ACTIVE.value,
                hold_expires_at=hold_until,
            )
        )
    req.remaining_shortage = req.units_required - len(own)
    if req.remaining_shortage == 0:
        set_request_status(db, req, RequestStatus.AWAITING_CLINICAL_RELEASE.value)
    elif own:
        set_request_status(db, req, RequestStatus.PARTIALLY_FULFILLED.value)
    return len(own)


def create_request(
    db: Session,
    user: User,
    *,
    blood_group: str,
    component: str,
    units_required: int,
    priority: str,
    needed_by: datetime,
    notes: str | None = None,
    patient_ref: str | None = None,
    start_search: bool = True,
) -> Request:
    if not user.hospital_id:
        raise HTTPException(400, "User is not attached to a hospital")
    hospital = db.query(Hospital).filter(Hospital.id == user.hospital_id).first()
    if not hospital or hospital.status != HospitalStatus.ACTIVE.value:
        raise HTTPException(400, "This hospital is not active")
    if units_required < 1:
        raise HTTPException(400, "units_required must be at least 1")

    req = Request(
        public_code=_public_code(db),
        hospital_id=user.hospital_id,
        created_by_id=user.id,
        blood_group=blood_group,
        component=component,
        units_required=units_required,
        priority=priority,
        needed_by=needed_by,
        status=RequestStatus.SEARCHING.value,
        status_changed_at=datetime.now(timezone.utc),
        current_radius_km=10,
        remaining_shortage=units_required,
        notes=notes,
        patient_ref=patient_ref,
    )
    db.add(req)
    db.flush()

    own_reserved = reserve_own_stock(db, req)

    log_action(
        db,
        actor_id=user.id,
        action="request.create",
        entity_type="request",
        entity_id=req.public_code,
        meta={"own_reserved": own_reserved, "shortage": req.remaining_shortage},
    )
    db.flush()

    if start_search and req.remaining_shortage > 0:
        start_fulfilment(db, req)

    db.commit()
    return get_request(db, req.id)


def get_request(db: Session, request_id: int) -> Request:
    req = (
        db.query(Request)
        .options(
            joinedload(Request.hospital),
            joinedload(Request.offers).joinedload(Offer.hospital),
            joinedload(Request.reservations).joinedload(Reservation.unit),
            joinedload(Request.reservations).joinedload(Reservation.transfer),
            joinedload(Request.reservations).joinedload(Reservation.hospital),
        )
        .filter(Request.id == request_id)
        .first()
    )
    if not req:
        raise HTTPException(404, "Request not found")
    return req


_CANCELLABLE_REQUEST_STATUSES = {
    RequestStatus.SEARCHING.value,
    RequestStatus.PARTIALLY_FULFILLED.value,
    RequestStatus.DONOR_OUTREACH.value,
    RequestStatus.AWAITING_DONOR_UNITS.value,
    RequestStatus.AWAITING_CLINICAL_RELEASE.value,
}


def cancel_request(db: Session, user: User, request_id: int) -> Request:
    """Cancel a request that is still being filled: close open offers, release active holds, free the reserved units."""
    req = get_request(db, request_id)
    if req.hospital_id != user.hospital_id:
        raise HTTPException(403, "Not your hospital request")
    if req.status not in _CANCELLABLE_REQUEST_STATUSES:
        raise HTTPException(400, "This request can only be cancelled before clinical release")
    cancel_open_offers(db, req.id)
    close_open_invites(db, req.id)
    for reservation in req.reservations:
        if reservation.status == ReservationStatus.ACTIVE.value:
            reservation.status = ReservationStatus.RELEASED.value
            if reservation.unit and reservation.unit.status == UnitStatus.RESERVED.value:
                reservation.unit.status = UnitStatus.AVAILABLE.value
            fail_pending_transfer(reservation)
    recount_shortage(db, req)
    set_request_status(db, req, RequestStatus.CANCELLED.value)
    log_action(db, actor_id=user.id, action="request.cancel", entity_type="request", entity_id=req.public_code)
    db.commit()
    return get_request(db, request_id)


def cancel_reservation(db: Session, user: User, request_id: int, reservation_id: int) -> Request:
    """Release one held unit before clinical release and look for a replacement."""
    req = db.execute(select(Request).where(Request.id == request_id).with_for_update()).scalar_one_or_none()
    if not req:
        raise HTTPException(404, "Request not found")
    if req.hospital_id != user.hospital_id:
        raise HTTPException(403, "Not your hospital request")
    reservation = db.execute(
        select(Reservation).where(Reservation.id == reservation_id, Reservation.request_id == req.id).with_for_update()
    ).scalar_one_or_none()
    if not reservation:
        raise HTTPException(404, "Reservation not found")
    if req.status not in _CANCELLABLE_REQUEST_STATUSES:
        raise HTTPException(400, "A reservation can only be cancelled before clinical release")
    if reservation.status != ReservationStatus.ACTIVE.value:
        raise HTTPException(400, f"Reservation is {reservation.status}")

    reservation.status = ReservationStatus.RELEASED.value
    unit = reservation.unit
    if unit and unit.status == UnitStatus.RESERVED.value:
        unit.status = UnitStatus.AVAILABLE.value
    fail_pending_transfer(reservation)
    unit_code = unit.unit_code if unit else str(reservation.unit_id)
    if reservation.hospital_id != req.hospital_id:
        build_notifier(db).notify(
            hospital_id=reservation.hospital_id,
            title=f"Reservation cancelled for {req.public_code}",
            body=f"Unit {unit_code} is no longer needed for this request and is available again.",
        )
    log_action(
        db,
        actor_id=user.id,
        action="reservation.cancel",
        entity_type="reservation",
        entity_id=reservation.id,
        meta={"request": req.public_code, "unit": unit_code},
    )
    db.flush()
    resume_fulfilment(db, req)
    db.commit()
    return get_request(db, request_id)


def list_requests_for_hospital(db: Session, hospital_id: int) -> list[Request]:
    return (
        db.query(Request)
        .filter(Request.hospital_id == hospital_id)
        .order_by(Request.created_at.desc())
        .all()
    )


_CLOSED_REQUEST_STATUSES = {
    RequestStatus.PENDING_VERIFICATION.value,
    RequestStatus.CLOSED.value,
    RequestStatus.CANCELLED.value,
    RequestStatus.REJECTED.value,
    RequestStatus.EXPIRED.value,
}
_FILLED_REQUEST_STATUSES = {
    RequestStatus.AWAITING_CLINICAL_RELEASE.value,
    RequestStatus.RELEASED_FOR_DISPATCH.value,
    RequestStatus.DISPATCHED.value,
    RequestStatus.RECEIVED.value,
}


def recount_shortage(db: Session, req: Request) -> None:
    """Recount live reservations and move the request status with the shortage.

    A filled request that loses reserved units must leave its filled status, so staff
    and the family tracking page see the reopened shortage.
    """
    active = (
        db.query(Reservation)
        .filter(
            Reservation.request_id == req.id,
            Reservation.status.in_(ALLOCATED_RESERVATION_STATUSES),
        )
        .count()
    )
    req.remaining_shortage = max(0, req.units_required - active)
    if req.status in _CLOSED_REQUEST_STATUSES:
        return
    if req.remaining_shortage == 0:
        close_open_invites(db, req.id)
        if req.status in {
            RequestStatus.SEARCHING.value,
            RequestStatus.PARTIALLY_FULFILLED.value,
            RequestStatus.DONOR_OUTREACH.value,
            RequestStatus.AWAITING_DONOR_UNITS.value,
        }:
            set_request_status(db, req, RequestStatus.AWAITING_CLINICAL_RELEASE.value)
        return
    if req.status in _FILLED_REQUEST_STATUSES or (
        req.status == RequestStatus.PARTIALLY_FULFILLED.value and active == 0
    ):
        next_status = (
            RequestStatus.PARTIALLY_FULFILLED.value if active > 0 else RequestStatus.SEARCHING.value
        )
        set_request_status(db, req, next_status)
    elif active > 0 and req.status == RequestStatus.SEARCHING.value:
        set_request_status(db, req, RequestStatus.PARTIALLY_FULFILLED.value)


def _reserve_new_own_stock(db: Session, req: Request) -> None:
    """Top up from own units this request has not held before, so an expired hold is not renewed."""
    hospital = db.get(Hospital, req.hospital_id)
    if not hospital or hospital.status != HospitalStatus.ACTIVE.value:
        return
    if not hospital_stock_is_fresh(db, req.hospital_id):
        return
    held_before = {unit_id for (unit_id,) in db.query(Reservation.unit_id).filter(Reservation.request_id == req.id)}
    candidates = matching_available_units(
        db,
        hospital_id=req.hospital_id,
        blood_group=req.blood_group,
        component=req.component,
        lock=True,
        allowed_groups=allowed_groups(req.blood_group, req.component, bool(req.allow_compatible_substitution)),
    )
    fresh = [unit for unit in candidates if unit.id not in held_before][: req.remaining_shortage]
    if not fresh:
        return
    hold_until = hold_deadline(req.priority, get_or_create_config(db), req.needed_by)
    for unit in fresh:
        unit.status = UnitStatus.RESERVED.value
        db.add(
            Reservation(
                request_id=req.id,
                unit_id=unit.id,
                hospital_id=req.hospital_id,
                status=ReservationStatus.ACTIVE.value,
                hold_expires_at=hold_until,
            )
        )
    db.flush()
    recount_shortage(db, req)
    log_action(
        db,
        actor_id=None,
        action="request.reserve_own_stock",
        entity_type="request",
        entity_id=req.public_code,
        meta={"units": [unit.unit_code for unit in fresh]},
        hospital_id=req.hospital_id,
    )


def resume_fulfilment(db: Session, req: Request) -> None:
    """After a shortage reopens: own stock first, then hospitals, then donors if no hospital is left."""
    recount_shortage(db, req)
    if req.remaining_shortage <= 0 or not request_is_open(req):
        return
    _reserve_new_own_stock(db, req)
    if req.remaining_shortage <= 0:
        cancel_open_offers(db, req.id)
        return
    still_open = db.query(Offer.id).filter(Offer.request_id == req.id, Offer.status == OfferStatus.OPEN.value).first()
    if still_open:
        return
    start_fulfilment(db, req)
