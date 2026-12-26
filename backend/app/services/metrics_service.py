"""Success measures from the project document. Counts only; no patient data."""

from datetime import timezone

from sqlalchemy.orm import Session

from app.core.enums import DonorAlertStatus, OfferStatus, ReservationStatus, UnitStatus
from app.models import Appointment, BloodUnit, Donation, DonorAlert, Offer, Request, Reservation

_FULFILLED = {
    "Fully allocated",
    "Awaiting clinical release",
    "Dispatched",
    "Received",
    "Closed",
}


def _aware(value):
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def success_measures(db: Session) -> dict:
    hours = []
    fulfilled = (
        db.query(Request)
        .filter(Request.remaining_shortage == 0, Request.status.in_(list(_FULFILLED)))
        .all()
    )
    for req in fulfilled:
        start = _aware(req.created_at)
        end = _aware(req.status_changed_at or req.created_at)
        if start and end:
            hours.append(max((end - start).total_seconds() / 3600, 0))

    decided_statuses = [OfferStatus.ACCEPTED.value, OfferStatus.REJECTED.value, OfferStatus.EXPIRED.value]
    decided = db.query(Offer).filter(Offer.status.in_(decided_statuses)).count()
    accepted = db.query(Offer).filter(Offer.status == OfferStatus.ACCEPTED.value).count()

    hospital_units = 0
    donor_units = 0
    live = [ReservationStatus.ACTIVE.value, ReservationStatus.COMMITTED.value]
    for reservation in db.query(Reservation).filter(Reservation.status.in_(live)).all():
        unit = db.query(BloodUnit).filter(BloodUnit.id == reservation.unit_id).first()
        if unit and unit.donation_id:
            donor_units += 1
        else:
            hospital_units += 1

    invited = db.query(DonorAlert).count()
    cleared = 0
    for alert in db.query(DonorAlert).filter(DonorAlert.status == DonorAlertStatus.ACCEPTED.value).all():
        appointment = db.query(Appointment).filter(Appointment.donor_alert_id == alert.id).first()
        if not appointment:
            continue
        donation = db.query(Donation).filter(Donation.appointment_id == appointment.id).first()
        if not donation:
            continue
        unit = db.query(BloodUnit).filter(BloodUnit.donation_id == donation.id).first()
        if unit and unit.status not in {UnitStatus.QUARANTINED.value, UnitStatus.DISCARDED.value}:
            cleared += 1

    covered = hospital_units + donor_units
    return {
        "average_hours_to_full_allocation": round(sum(hours) / len(hours), 2) if hours else None,
        "hospital_response_rate": round(accepted / decided, 3) if decided else None,
        "hospital_stock_share": round(hospital_units / covered, 3) if covered else None,
        "donation_share": round(donor_units / covered, 3) if covered else None,
        "invited_donors_cleared_rate": round(cleared / invited, 3) if invited else None,
    }
