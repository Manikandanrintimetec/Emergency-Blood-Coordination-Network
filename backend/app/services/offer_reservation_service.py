from __future__ import annotations

from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.core.enums import OfferStatus, ReservationStatus, TransferStatus, UnitStatus
from app.models import BloodUnit, Offer, Request, Reservation, Transfer, User
from app.rules.compatibility import unit_matches
from app.rules.donor_rules import as_utc
from app.rules.holds import hold_deadline
from app.rules.matching import unit_is_offerable
from app.services.audit_service import log_action
from app.services.config_service import get_or_create_config, hospital_stock_is_fresh
from app.services.escalation_service import cancel_open_offers
from app.services.fulfilment_orchestrator import on_search_wave_finished
from app.notifications.factory import build_notifier
from app.services.request_service import recount_shortage, resume_fulfilment


def _notify_requesting_hospital(db: Session, req: Request, title: str, body: str) -> None:
    build_notifier(db).notify(hospital_id=req.hospital_id, title=title, body=body)


def inbox_for_hospital(db: Session, hospital_id: int) -> list[Offer]:
    return (
        db.query(Offer)
        .options(joinedload(Offer.hospital), joinedload(Offer.request).joinedload(Request.hospital))
        .filter(Offer.hospital_id == hospital_id)
        .order_by(Offer.created_at.desc())
        .all()
    )


def accept_offer(db: Session, user: User, offer_id: int, unit_codes: list[str]) -> Offer:
    if not user.hospital_id:
        raise HTTPException(400, "User is not attached to a hospital")
    if not unit_codes:
        raise HTTPException(400, "Select at least one unit")

    cfg = get_or_create_config(db)

    # Lock offer + request in one transaction
    offer = db.execute(select(Offer).where(Offer.id == offer_id).with_for_update()).scalar_one_or_none()
    if not offer:
        raise HTTPException(404, "Offer not found")
    if offer.hospital_id != user.hospital_id:
        raise HTTPException(403, "Offer belongs to another hospital")
    if offer.status != OfferStatus.OPEN.value:
        raise HTTPException(400, f"Offer is {offer.status}")
    if as_utc(offer.expires_at) < datetime.now(timezone.utc):
        offer.status = OfferStatus.EXPIRED.value
        late_req = db.execute(select(Request).where(Request.id == offer.request_id).with_for_update()).scalar_one()
        log_action(
            db,
            actor_id=None,
            action="offer.expire",
            entity_type="offer",
            entity_id=offer.id,
            meta={"request": late_req.public_code},
            hospital_id=late_req.hospital_id,
        )
        _notify_requesting_hospital(
            db,
            late_req,
            f"Offer expired for {late_req.public_code}",
            "A hospital did not respond before the timeout. Search continues if units are still needed.",
        )
        db.flush()
        on_search_wave_finished(db, late_req)
        db.commit()
        raise HTTPException(400, "Offer expired")

    req = db.execute(select(Request).where(Request.id == offer.request_id).with_for_update()).scalar_one()
    if req.remaining_shortage <= 0:
        offer.status = OfferStatus.CANCELLED.value
        db.commit()
        raise HTTPException(400, "Shortage already fulfilled")
    if not hospital_stock_is_fresh(db, user.hospital_id):
        raise HTTPException(400, "Hospital stock is not fresh enough to reserve")

    units = (
        db.execute(
            select(BloodUnit)
            .where(BloodUnit.unit_code.in_(unit_codes), BloodUnit.hospital_id == user.hospital_id)
            .with_for_update()
        )
        .scalars()
        .all()
    )
    if len(units) != len(set(unit_codes)):
        raise HTTPException(400, "One or more unit codes are invalid")

    accepted: list[BloodUnit] = []
    for unit in units:
        if not unit_is_offerable(unit):
            raise HTTPException(400, f"Unit {unit.unit_code} is not available")
        if not unit_matches(
            req.blood_group,
            req.component,
            unit.blood_group,
            unit.component,
            bool(req.allow_compatible_substitution),
        ):
            raise HTTPException(400, f"Unit {unit.unit_code} does not match request")
        accepted.append(unit)

    take = accepted[: req.remaining_shortage]
    hold_until = hold_deadline(req.priority, cfg, req.needed_by)
    for unit in take:
        unit.status = UnitStatus.RESERVED.value
        reservation = Reservation(
            request_id=req.id,
            unit_id=unit.id,
            hospital_id=user.hospital_id,
            status=ReservationStatus.ACTIVE.value,
            hold_expires_at=hold_until,
        )
        db.add(reservation)
        db.flush()
        if user.hospital_id != req.hospital_id:
            db.add(
                Transfer(
                    reservation_id=reservation.id,
                    from_hospital_id=user.hospital_id,
                    to_hospital_id=req.hospital_id,
                    status=TransferStatus.PENDING_DISPATCH.value,
                )
            )

    offer.units_accepted = len(take)
    offer.status = OfferStatus.ACCEPTED.value
    _notify_requesting_hospital(db, req, f"Offer accepted for {req.public_code}", f"{len(take)} unit(s) reserved.")
    recount_shortage(db, req)
    if req.remaining_shortage == 0:
        cancel_open_offers(db, req.id)
    else:
        db.flush()
        on_search_wave_finished(db, req)

    log_action(
        db,
        actor_id=user.id,
        action="offer.accept",
        entity_type="offer",
        entity_id=offer.id,
        meta={"units": [u.unit_code for u in take], "request": req.public_code},
    )
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Unit already reserved")
    return offer


def reject_offer(db: Session, user: User, offer_id: int, reason: str) -> Offer:
    offer = db.query(Offer).filter(Offer.id == offer_id).first()
    if not offer:
        raise HTTPException(404, "Offer not found")
    if offer.hospital_id != user.hospital_id:
        raise HTTPException(403, "Offer belongs to another hospital")
    if offer.status != OfferStatus.OPEN.value:
        raise HTTPException(400, f"Offer is {offer.status}")
    offer.status = OfferStatus.REJECTED.value
    offer.reject_reason = reason or "No reason provided"
    req_for_notice = db.query(Request).filter(Request.id == offer.request_id).first()
    if req_for_notice:
        _notify_requesting_hospital(
            db,
            req_for_notice,
            f"Offer rejected for {req_for_notice.public_code}",
            offer.reject_reason,
        )
    req = db.query(Request).filter(Request.id == offer.request_id).first()
    log_action(
        db,
        actor_id=user.id,
        action="offer.reject",
        entity_type="offer",
        entity_id=offer.id,
        meta={"reason": offer.reject_reason},
    )
    if req:
        on_search_wave_finished(db, req)
    db.commit()
    db.refresh(offer)
    return offer


def release_active_reservations_for_hospital(db: Session, hospital_id: int) -> int:
    """Drop pre-dispatch holds when a hospital is suspended. In-transit units stay."""
    rows = (
        db.query(Reservation)
        .filter(Reservation.hospital_id == hospital_id, Reservation.status == ReservationStatus.ACTIVE.value)
        .all()
    )
    touched: set[int] = set()
    released = 0
    for reservation in rows:
        transfer = reservation.transfer
        if transfer and transfer.status != TransferStatus.PENDING_DISPATCH.value:
            continue
        if reservation.unit and reservation.unit.status == UnitStatus.RESERVED.value:
            reservation.unit.status = UnitStatus.AVAILABLE.value
        reservation.status = ReservationStatus.RELEASED.value
        if transfer and transfer.status == TransferStatus.PENDING_DISPATCH.value:
            transfer.status = TransferStatus.FAILED.value
        log_action(
            db,
            actor_id=None,
            action="reservation.release",
            entity_type="reservation",
            entity_id=reservation.id,
            meta={"request": reservation.request.public_code, "reason": "Hospital suspended"},
            hospital_id=reservation.request.hospital_id,
        )
        touched.add(reservation.request_id)
        released += 1

    open_offers = (
        db.query(Offer)
        .filter(Offer.hospital_id == hospital_id, Offer.status == OfferStatus.OPEN.value)
        .all()
    )
    for offer in open_offers:
        offer.status = OfferStatus.CANCELLED.value
        touched.add(offer.request_id)

    for request_id in touched:
        req = db.query(Request).filter(Request.id == request_id).first()
        if not req:
            continue
        resume_fulfilment(db, req)
    return released
