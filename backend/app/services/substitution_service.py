"""Clinician-approved compatible-group search after exact stock is exhausted."""

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.enums import OfferStatus, Priority
from app.models import Offer, Request, User
from app.rules.compatibility import substitution_supported
from app.rules.donor_rules import request_is_open
from app.services.audit_service import log_action
from app.services.fulfilment_orchestrator import hospital_search_exhausted
from app.services.request_service import get_request, resume_fulfilment


def enable_substitution(db: Session, user: User, request_id: int) -> Request:
    req = get_request(db, request_id)
    if req.hospital_id != user.hospital_id:
        raise HTTPException(403, "Not your hospital request")
    if req.priority not in {Priority.CRITICAL.value, Priority.URGENT.value}:
        raise HTTPException(400, "Compatible groups can be used only for a critical or urgent shortage")
    if not substitution_supported(req.component):
        raise HTTPException(400, "Compatible-group substitution is only for red cells or whole blood")
    if req.remaining_shortage <= 0 or not request_is_open(req):
        raise HTTPException(400, "This request is not open for more units")
    if req.allow_compatible_substitution:
        raise HTTPException(409, "Compatible-group substitution is already enabled")
    if not hospital_search_exhausted(db, req):
        raise HTTPException(400, "Enable substitution after the exact-group hospital search is finished")
    req.allow_compatible_substitution = True
    # Hospitals that already answered for the exact group may still hold a compatible unit.
    for offer in db.query(Offer).filter(
        Offer.request_id == req.id,
        Offer.status.in_([OfferStatus.REJECTED.value, OfferStatus.EXPIRED.value, OfferStatus.CANCELLED.value]),
    ):
        offer.status = OfferStatus.CANCELLED.value
    log_action(
        db,
        actor_id=user.id,
        action="request.substitution.enable",
        entity_type="request",
        entity_id=req.public_code,
        meta={"blood_group": req.blood_group, "component": req.component},
        hospital_id=req.hospital_id,
    )
    db.flush()
    resume_fulfilment(db, req)
    db.commit()
    return get_request(db, request_id)
