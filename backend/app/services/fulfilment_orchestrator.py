"""Hand-off from exhausted hospital search to donor outreach when rules allow."""

from __future__ import annotations

import logging

from sqlalchemy.orm import Session

from app.core.enums import OfferStatus
from app.models import Offer, Request
from app.rules.donor_rules import donor_outreach_allowed, request_is_open
from app.services.config_service import get_or_create_config, radius_ladder
from app.services.donor_outreach_service import start_donor_outreach
from app.services.escalation_service import advance_search, start_hospital_search

logger = logging.getLogger("ebcn.fulfilment")


def hospital_search_exhausted(db: Session, req: Request) -> bool:
    cfg = get_or_create_config(db)
    ladder = radius_ladder(cfg)
    max_r = max(ladder) if ladder else cfg.max_radius_km
    open_count = (
        db.query(Offer)
        .filter(Offer.request_id == req.id, Offer.status == OfferStatus.OPEN.value)
        .count()
    )
    if open_count > 0:
        return False
    if req.remaining_shortage <= 0:
        return False
    # At max radius and no open offers left (all accepted/rejected/expired/cancelled)
    return req.current_radius_km >= max_r


def maybe_handoff_to_donors(db: Session, req: Request) -> dict:
    if req.remaining_shortage <= 0:
        return {"handoff": False, "reason": "fulfilled"}
    if not hospital_search_exhausted(db, req):
        return {"handoff": False, "reason": "search_still_active"}
    cfg = get_or_create_config(db)
    ok, reason = donor_outreach_allowed(req, cfg)
    if not ok:
        note = f" | Hospital protocol: {reason}"
        if request_is_open(req) and note not in (req.notes or ""):
            req.notes = (req.notes or "") + note
        return {"handoff": False, "reason": reason}
    try:
        alerts = start_donor_outreach(db, req)
    except Exception as exc:  # noqa: BLE001 — keep search completion resilient
        logger.exception("Donor outreach failed for request %s", req.public_code)
        req.notes = (req.notes or "") + " | Donor outreach failed; staff should follow the hospital protocol"
        return {"handoff": False, "reason": str(exc)}
    return {"handoff": True, "invited": len(alerts), "status": req.status}


def on_search_wave_finished(db: Session, req: Request) -> None:
    """Call after reject/expire when no open offers remain."""
    open_left = (
        db.query(Offer)
        .filter(Offer.request_id == req.id, Offer.status == OfferStatus.OPEN.value)
        .count()
    )
    if open_left > 0 or req.remaining_shortage <= 0:
        return
    new_offers = advance_search(db, req)
    if new_offers:
        return
    # advance returned nothing → try donor handoff
    maybe_handoff_to_donors(db, req)


def start_fulfilment(db: Session, req: Request) -> list[Offer]:
    """Start the hospital search; if no hospital can supply at all, hand over to donors or record the protocol."""
    offers = start_hospital_search(db, req)
    if not offers:
        maybe_handoff_to_donors(db, req)
    return offers
