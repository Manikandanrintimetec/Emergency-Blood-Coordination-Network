from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.core.enums import HospitalStatus, OfferStatus, Priority, RequestStatus, UnitStatus
from app.models import BloodUnit, Hospital, Offer, Request
from app.notifications.factory import build_notifier
from app.rules.compatibility import allowed_groups
from app.rules.geo import haversine_km
from app.rules.matching import freshness_penalty, stock_fresh_enough, unit_is_offerable
from app.services.audit_service import log_action
from app.services.config_service import get_or_create_config, radius_ladder
from app.services.status_service import set_request_status


def _timeout_minutes(priority: str, cfg) -> int:
    if priority == Priority.CRITICAL.value:
        return cfg.timeout_critical_minutes
    if priority == Priority.URGENT.value:
        return cfg.timeout_urgent_minutes
    return cfg.timeout_normal_minutes


def _local_stamp(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone().strftime("%d %b %Y, %I:%M %p")


def request_alert_body(
    req: Request,
    *,
    from_hospital: str,
    units: int,
    radius_km: int,
    distance_km: float,
    timeout_minutes: int,
    respond_by: datetime,
) -> str:
    return (
        f"From {from_hospital}. {req.blood_group} {req.component}: {units} unit(s). "
        f"Priority {req.priority}: respond within {timeout_minutes} minutes, by {_local_stamp(respond_by)}. "
        f"Search radius {radius_km} km (distance ~{distance_km:.1f} km)."
    )


def _top_n(priority: str, cfg) -> int:
    if priority == Priority.CRITICAL.value:
        return cfg.top_n_critical
    return cfg.top_n_default


def start_hospital_search(db: Session, req: Request) -> list[Offer]:
    cfg = get_or_create_config(db)
    ladder = radius_ladder(cfg)
    req.current_radius_km = ladder[0] if ladder else 10
    req.current_wave = 0
    if req.remaining_shortage > 0 and req.status != RequestStatus.PARTIALLY_FULFILLED.value:
        allocated = max(0, req.units_required - req.remaining_shortage)
        next_status = (
            RequestStatus.PARTIALLY_FULFILLED.value if allocated > 0 else RequestStatus.SEARCHING.value
        )
        set_request_status(db, req, next_status)
    return advance_search(db, req)


def advance_search(db: Session, req: Request) -> list[Offer]:
    if req.remaining_shortage <= 0:
        return []

    cfg = get_or_create_config(db)
    ladder = radius_ladder(cfg)
    requesting = db.query(Hospital).filter(Hospital.id == req.hospital_id).first()
    if not requesting:
        return []

    offer_query = db.query(Offer).filter(Offer.request_id == req.id)
    if req.allow_compatible_substitution:
        offer_query = offer_query.filter(Offer.status.in_([OfferStatus.OPEN.value, OfferStatus.ACCEPTED.value]))
    already = {o.hospital_id for o in offer_query.all()}
    already.add(req.hospital_id)

    candidates: list[tuple[float, int, int, Hospital]] = []
    hospitals = (
        db.query(Hospital)
        .filter(Hospital.status == HospitalStatus.ACTIVE.value, Hospital.id.notin_(list(already) or [-1]))
        .all()
    )
    for h in hospitals:
        dist = haversine_km(requesting.latitude, requesting.longitude, h.latitude, h.longitude)
        if dist > req.current_radius_km or not stock_fresh_enough(h, cfg):
            continue
        units = (
            db.query(BloodUnit)
            .filter(
                BloodUnit.hospital_id == h.id,
                BloodUnit.blood_group.in_(allowed_groups(req.blood_group, req.component, bool(req.allow_compatible_substitution))),
                BloodUnit.component == req.component,
                BloodUnit.status == UnitStatus.AVAILABLE.value,
            )
            .all()
        )
        qty = sum(1 for u in units if unit_is_offerable(u))
        if qty <= 0:
            continue
        # Distance, then fresher stock, then more matching units.
        candidates.append((dist, freshness_penalty(h, cfg), -qty, h))
    candidates.sort(key=lambda x: (x[0], x[1], x[2]))

    n = _top_n(req.priority, cfg)
    picked = [(dist, h) for dist, _pen, _qty, h in candidates[:n]]
    if not picked:
        # widen radius or finish
        try:
            idx = ladder.index(req.current_radius_km)
        except ValueError:
            idx = 0
        if idx + 1 < len(ladder):
            req.current_radius_km = ladder[idx + 1]
            req.current_wave = 0
            return advance_search(db, req)
        # search exhausted
        return []

    req.current_wave += 1
    expires = datetime.now(timezone.utc) + timedelta(minutes=_timeout_minutes(req.priority, cfg))
    notifier = build_notifier(db)
    offers: list[Offer] = []
    for dist, h in picked:
        offer = Offer(
            request_id=req.id,
            hospital_id=h.id,
            wave=req.current_wave,
            radius_km=req.current_radius_km,
            units_requested=req.remaining_shortage,
            status=OfferStatus.OPEN.value,
            expires_at=expires,
        )
        db.add(offer)
        notifier.notify(
            hospital_id=h.id,
            title=f"Blood request {req.public_code}",
            body=request_alert_body(
                req,
                from_hospital=requesting.name,
                units=req.remaining_shortage,
                radius_km=req.current_radius_km,
                distance_km=dist,
                timeout_minutes=_timeout_minutes(req.priority, cfg),
                respond_by=expires,
            ),
        )
        offers.append(offer)
    db.flush()
    return offers


def cancel_open_offers(db: Session, request_id: int) -> None:
    open_offers = (
        db.query(Offer)
        .filter(Offer.request_id == request_id, Offer.status == OfferStatus.OPEN.value)
        .all()
    )
    for o in open_offers:
        o.status = OfferStatus.CANCELLED.value


def expire_due_offers(db: Session) -> int:
    now = datetime.now(timezone.utc)
    due = (
        db.query(Offer)
        .filter(Offer.status == OfferStatus.OPEN.value, Offer.expires_at <= now)
        .all()
    )
    count = 0
    touched: set[int] = set()
    for o in due:
        o.status = OfferStatus.EXPIRED.value
        touched.add(o.request_id)
        count += 1
        req = db.query(Request).filter(Request.id == o.request_id).first()
        if req:
            log_action(
                db,
                actor_id=None,
                action="offer.expire",
                entity_type="offer",
                entity_id=o.id,
                meta={"request": req.public_code},
                hospital_id=req.hospital_id,
            )
            notifier = build_notifier(db)
            notifier.notify(
                hospital_id=req.hospital_id,
                title=f"Offer expired for {req.public_code}",
                body="A hospital did not respond before the timeout. Search continues if units are still needed.",
            )
    for rid in touched:
        req = db.query(Request).filter(Request.id == rid).first()
        if req and req.remaining_shortage > 0:
            from app.services.fulfilment_orchestrator import on_search_wave_finished

            on_search_wave_finished(db, req)
    if count:
        db.commit()
    return count
