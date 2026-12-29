"""Success measures from the project document. Counts only; no patient data."""

from datetime import timezone

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session, aliased

from app.core.enums import (
    ALLOCATED_RESERVATION_STATUSES,
    DonorAlertStatus,
    OfferStatus,
    RequestStatus,
    ReservationStatus,
    UnitStatus,
)
from app.models import (
    Appointment,
    BloodUnit,
    Donation,
    DonorAlert,
    Offer,
    Pledge,
    Request,
    Reservation,
    TrackingLink,
    User,
)
from app.services.audit_service import log_action

_FULFILLED = {
    RequestStatus.AWAITING_CLINICAL_RELEASE.value,
    RequestStatus.RELEASED_FOR_DISPATCH.value,
    RequestStatus.DISPATCHED.value,
    RequestStatus.RECEIVED.value,
    RequestStatus.CLOSED.value,
}
_LIVE = [ReservationStatus.ACTIVE.value, ReservationStatus.COMMITTED.value]


def _aware(value):
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _ratio(part: int, whole: int) -> float | None:
    return round(part / whole, 3) if whole else None


def _allocation_hours(db: Session) -> list[float]:
    """Time from request to its first full allocation, unaffected by later dispatch or closure."""
    last_reserved = (
        select(func.max(Reservation.created_at))
        .where(Reservation.request_id == Request.id, Reservation.status.in_(ALLOCATED_RESERVATION_STATUSES))
        .scalar_subquery()
    )
    rows = (
        db.query(Request.created_at, Request.fully_allocated_at, last_reserved)
        .filter(Request.remaining_shortage == 0, Request.status.in_(list(_FULFILLED)))
        .all()
    )
    hours = []
    for created_at, allocated_at, reserved_at in rows:
        start = _aware(created_at)
        end = _aware(allocated_at or reserved_at)
        if start and end:
            hours.append(max((end - start).total_seconds() / 3600, 0))
    return hours


def _response_rate(db: Session) -> float | None:
    """Accepting or rejecting an offer before it times out both count as a response."""
    counts = dict(db.query(Offer.status, func.count(Offer.id)).group_by(Offer.status).all())
    answered = counts.get(OfferStatus.ACCEPTED.value, 0) + counts.get(OfferStatus.REJECTED.value, 0)
    return _ratio(answered, answered + counts.get(OfferStatus.EXPIRED.value, 0))


def _unit_sources(db: Session) -> tuple[int, int]:
    rows = (
        db.query(BloodUnit.donation_id.isnot(None), func.count(Reservation.id))
        .join(Reservation, Reservation.unit_id == BloodUnit.id)
        .filter(Reservation.status.in_(ALLOCATED_RESERVATION_STATUSES))
        .group_by(BloodUnit.donation_id.isnot(None))
        .all()
    )
    counts = {bool(donated): count for donated, count in rows}
    return counts.get(False, 0), counts.get(True, 0)


def _cleared_donor_rate(db: Session) -> float | None:
    pledge_alert = aliased(DonorAlert)
    pledge_appointment = aliased(Appointment)
    pledge_donors = (
        select(pledge_alert.donor_id)
        .join(pledge_appointment, pledge_appointment.donor_alert_id == pledge_alert.id)
        .join(Pledge, Pledge.appointment_id == pledge_appointment.id)
    )
    invited = db.query(DonorAlert).filter(DonorAlert.donor_id.notin_(pledge_donors)).count()
    cleared = (
        db.query(func.count(func.distinct(DonorAlert.id)))
        .join(Appointment, Appointment.donor_alert_id == DonorAlert.id)
        .join(Donation, Donation.appointment_id == Appointment.id)
        .join(BloodUnit, BloodUnit.donation_id == Donation.id)
        .filter(
            DonorAlert.status == DonorAlertStatus.ACCEPTED.value,
            DonorAlert.donor_id.notin_(pledge_donors),
            BloodUnit.status.notin_([UnitStatus.QUARANTINED.value, UnitStatus.DISCARDED.value]),
        )
        .scalar()
    )
    return _ratio(cleared or 0, invited)


def _double_reservations(db: Session) -> int:
    doubled = (
        select(Reservation.unit_id)
        .where(Reservation.status.in_(_LIVE))
        .group_by(Reservation.unit_id)
        .having(func.count(Reservation.id) > 1)
        .subquery()
    )
    return db.query(func.count()).select_from(doubled).scalar() or 0


def _family_call_measures(db: Session) -> dict:
    tracked = select(TrackingLink.id).where(TrackingLink.request_id == Request.id).exists()
    rows = (
        db.query(tracked, func.count(Request.id), func.coalesce(func.sum(Request.family_calls), 0))
        .group_by(tracked)
        .all()
    )
    groups = {bool(has_link): (requests, int(calls)) for has_link, requests, calls in rows}
    with_link, calls_with = groups.get(True, (0, 0))
    without_link, calls_without = groups.get(False, (0, 0))
    return {
        "family_calls_total": calls_with + calls_without,
        "family_calls_per_tracked_request": round(calls_with / with_link, 2) if with_link else None,
        "family_calls_per_untracked_request": round(calls_without / without_link, 2) if without_link else None,
    }


def success_measures(db: Session) -> dict:
    hours = _allocation_hours(db)
    hospital_units, donor_units = _unit_sources(db)
    covered = hospital_units + donor_units
    return {
        "average_hours_to_full_allocation": round(sum(hours) / len(hours), 4) if hours else None,
        "hospital_response_rate": _response_rate(db),
        "hospital_stock_share": _ratio(hospital_units, covered),
        "donation_share": _ratio(donor_units, covered),
        "invited_donors_cleared_rate": _cleared_donor_rate(db),
        "double_reservations": _double_reservations(db),
        **_family_call_measures(db),
    }


def record_family_call(db: Session, user: User, request_id: int) -> Request:
    req = db.execute(select(Request).where(Request.id == request_id).with_for_update()).scalar_one_or_none()
    if not req:
        raise HTTPException(404, "Request not found")
    if req.hospital_id != user.hospital_id:
        raise HTTPException(403, "Not your hospital request")
    req.family_calls = (req.family_calls or 0) + 1
    log_action(
        db,
        actor_id=user.id,
        action="request.family_call",
        entity_type="request",
        entity_id=req.public_code,
        meta={"family_calls": req.family_calls},
    )
    db.commit()
    return req
