from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy.orm import Session, joinedload

from app.core.enums import DonorAlertStatus, HospitalStatus, RequestStatus, ReservationStatus, UnitStatus
from app.models import (
    Appointment,
    BloodUnit,
    Donation,
    Donor,
    DonorAlert,
    Hospital,
    Notification,
    Request,
    Reservation,
    User,
)
from app.notifications.factory import build_notifier
from app.rules.donor_rules import (
    as_utc,
    booking_slots,
    donor_outreach_allowed,
    invite_count_for_shortage,
    request_is_open,
    slot_problem,
    within_donor_radius,
)
from app.rules.holds import donor_hold_deadline
from app.rules.pincode import distance_km, donor_point
from app.services.audit_service import log_action
from app.services.config_service import get_or_create_config
from app.services.donor_service import active_deferrals, eligibility_precheck, get_donor_for_user
from app.services.status_service import set_request_status

_LIVE_APPOINTMENT = ("Booked", "Checked in")


def pipeline_count(db: Session, request_id: int) -> int:
    """Booked intents plus collected units still in testing. Not stock."""
    alerts = db.query(DonorAlert).filter(DonorAlert.request_id == request_id).all()
    count = 0
    for alert in alerts:
        appt = db.query(Appointment).filter(Appointment.donor_alert_id == alert.id).first()
        if not appt:
            continue
        if appt.status in _LIVE_APPOINTMENT:
            count += 1
            continue
        if appt.status != "Completed":
            continue
        donation = db.query(Donation).filter(Donation.appointment_id == appt.id).first()
        if not donation:
            continue
        unit = db.query(BloodUnit).filter(BloodUnit.donation_id == donation.id).first()
        if unit and unit.status == UnitStatus.QUARANTINED.value:
            count += 1
    return count


def close_open_invites(db: Session, request_id: int) -> None:
    invited = (
        db.query(DonorAlert)
        .filter(DonorAlert.request_id == request_id, DonorAlert.status == DonorAlertStatus.INVITED.value)
        .all()
    )
    if not invited:
        return
    req = db.get(Request, request_id)
    for alert in invited:
        alert.status = DonorAlertStatus.EXPIRED.value
        log_action(
            db,
            actor_id=None,
            action="donor.alert.close",
            entity_type="donor_alert",
            entity_id=alert.id,
            meta={"request": req.public_code} if req else None,
            hospital_id=req.hospital_id if req else None,
        )


def stop_extra_invites(db: Session, req: Request) -> None:
    if req.remaining_shortage > 0 and pipeline_count(db, req.id) < req.remaining_shortage:
        return
    close_open_invites(db, req.id)


def maybe_next_donor_wave(db: Session, req: Request, actor_id: int | None = None) -> list[DonorAlert]:
    if not request_is_open(req):
        close_open_invites(db, req.id)
        return []
    cfg = get_or_create_config(db)
    ok, reason = donor_outreach_allowed(req, cfg)
    notifier = build_notifier(db)
    if not ok:
        notifier.notify(
            hospital_id=req.hospital_id,
            title=f"Donor outreach stopped {req.public_code}",
            body=reason,
        )
        return []
    if pipeline_count(db, req.id) >= req.remaining_shortage:
        stop_extra_invites(db, req)
        return []
    try:
        return start_donor_outreach(db, req, actor_id=actor_id)
    except HTTPException:
        return []


def open_invite_count(db: Session, request_id: int) -> int:
    db.flush()
    return (
        db.query(DonorAlert)
        .filter(DonorAlert.request_id == request_id, DonorAlert.status == DonorAlertStatus.INVITED.value)
        .count()
    )


def extend_holds_for_donors(db: Session, req: Request) -> None:
    """Donation takes days, so units already reserved must outlast the short priority hold."""
    deadline = donor_hold_deadline(get_or_create_config(db), req.needed_by)
    reservations = (
        db.query(Reservation)
        .filter(Reservation.request_id == req.id, Reservation.status == ReservationStatus.ACTIVE.value)
        .all()
    )
    for reservation in reservations:
        current = reservation.hold_expires_at
        if current is not None and current.tzinfo is None:
            current = current.replace(tzinfo=timezone.utc)
        if current is None or current < deadline:
            reservation.hold_expires_at = deadline


def start_donor_outreach(db: Session, req: Request, actor_id: int | None = None) -> list[DonorAlert]:
    cfg = get_or_create_config(db)
    ok, reason = donor_outreach_allowed(req, cfg)
    if not ok:
        raise HTTPException(400, reason)

    week_ago = datetime.now(timezone.utc) - timedelta(days=7)
    recent_invites = db.query(DonorAlert.donor_id).filter(DonorAlert.created_at >= week_ago).all()
    from collections import Counter

    invite_counts = Counter(r[0] for r in recent_invites)
    hospital = db.query(Hospital).filter(Hospital.id == req.hospital_id).first()

    candidates = (
        db.query(Donor)
        .options(joinedload(Donor.user))
        .filter(Donor.blood_group == req.blood_group, Donor.available.is_(True), Donor.consent.is_(True))
        .all()
    )
    deferrals = active_deferrals(db)
    eligible: list[tuple[float, Donor]] = []
    for donor in candidates:
        if invite_counts[donor.id] >= cfg.donor_max_invites_per_week:
            continue
        if not eligibility_precheck(donor, deferrals.get(donor.id), cfg)["eligible_for_invite"]:
            continue
        exists = (
            db.query(DonorAlert)
            .filter(DonorAlert.request_id == req.id, DonorAlert.donor_id == donor.id)
            .first()
        )
        if exists:
            continue
        if not hospital:
            continue
        dist = distance_km(hospital.latitude, hospital.longitude, donor.home_pincode)
        if not within_donor_radius(dist, cfg.donor_max_radius_km):
            continue
        eligible.append((dist, donor))
    eligible.sort(key=lambda item: item[0])

    gap = max(req.remaining_shortage - pipeline_count(db, req.id), 0)
    if gap <= 0:
        stop_extra_invites(db, req)
        return []
    # Only top up to the target, so one decline replaces one donor.
    open_invites = open_invite_count(db, req.id)
    missing = max(invite_count_for_shortage(gap, cfg.donor_invites_per_unit) - open_invites, 0)
    need = min(missing, len(eligible))
    picked = [donor for _dist, donor in eligible[:need]]
    notifier = build_notifier(db)
    if not eligible and open_invites == 0:
        title = f"No donors in range {req.public_code}"
        body = f"No eligible {req.blood_group} donor was found within {cfg.donor_max_radius_km} km."
        sent = db.query(Notification.id).filter(Notification.title == title, Notification.body == body).first()
        if not sent:
            notifier.notify(hospital_id=req.hospital_id, title=title, body=body)
    alerts: list[DonorAlert] = []
    for donor in picked:
        alert = DonorAlert(request_id=req.id, donor_id=donor.id, status=DonorAlertStatus.INVITED.value)
        db.add(alert)
        alerts.append(alert)
        notifier.notify(
            user_id=donor.user_id,
            title=f"Donation invitation {req.public_code}",
            body=f"Need {req.blood_group} {req.component}. Shortage {req.remaining_shortage}. Appointment is not stock.",
            email=donor.user.email if donor.user else None,
        )

    if alerts:
        extend_holds_for_donors(db, req)
        if req.status != RequestStatus.AWAITING_DONOR_UNITS.value:
            set_request_status(db, req, RequestStatus.DONOR_OUTREACH.value)
    log_action(
        db,
        actor_id=actor_id,
        action="donor.outreach.start",
        entity_type="request",
        entity_id=req.public_code,
        meta={"invited": len(alerts), "shortage": req.remaining_shortage, "radius_km": cfg.donor_max_radius_km},
        hospital_id=req.hospital_id,
    )
    db.flush()
    return alerts


def booking_options(db: Session, user: User, alert_id: int) -> dict:
    """Blood centres nearest the donor's PIN area and the slots that fit this invitation."""
    donor = db.query(Donor).filter(Donor.user_id == user.id).first()
    if not donor:
        raise HTTPException(404, "Donor profile not found")
    alert = db.query(DonorAlert).filter(DonorAlert.id == alert_id, DonorAlert.donor_id == donor.id).first()
    if not alert:
        raise HTTPException(404, "Invitation not found")
    req = db.query(Request).filter(Request.id == alert.request_id).first()
    if not req:
        raise HTTPException(404, "Request not found")
    located = donor_point(donor.home_pincode) is not None
    centres = (
        db.query(Hospital)
        .filter(Hospital.is_blood_centre.is_(True), Hospital.status == HospitalStatus.ACTIVE.value)
        .all()
    )
    rows = [
        {
            "id": centre.id,
            "name": centre.name,
            "address": centre.address,
            "distance_km": round(distance_km(centre.latitude, centre.longitude, donor.home_pincode), 1)
            if located
            else None,
            "requesting": centre.id == req.hospital_id,
        }
        for centre in centres
    ]
    rows.sort(key=lambda row: (row["distance_km"] if located else 0, row["name"]))
    default = next((row["id"] for row in rows if row["requesting"]), rows[0]["id"] if rows else None)
    return {
        "centres": rows,
        "default_centre_id": default,
        "slots": [{"slot_at": slot.isoformat()} for slot in booking_slots(req.needed_by)],
    }


def accept_donor_alert(db: Session, user: User, alert_id: int, blood_centre_id: int, slot_at: datetime):
    donor = db.query(Donor).filter(Donor.user_id == user.id).first()
    if not donor:
        raise HTTPException(404, "Donor profile not found")
    alert = db.query(DonorAlert).filter(DonorAlert.id == alert_id, DonorAlert.donor_id == donor.id).first()
    if not alert:
        raise HTTPException(404, "Invitation not found")
    if alert.status != DonorAlertStatus.INVITED.value:
        raise HTTPException(400, f"Invitation is {alert.status}")
    if not donor.consent:
        raise HTTPException(400, "Give consent again before booking a donation")
    centre = db.query(Hospital).filter(Hospital.id == blood_centre_id, Hospital.is_blood_centre.is_(True)).first()
    if not centre:
        raise HTTPException(404, "Blood centre not found")
    if centre.status != HospitalStatus.ACTIVE.value:
        raise HTTPException(400, "This blood centre is not active")
    req = db.query(Request).filter(Request.id == alert.request_id).first()
    if not req or not request_is_open(req) or req.remaining_shortage <= 0:
        raise HTTPException(400, "This blood request no longer needs donations")
    slot_at = as_utc(slot_at)
    problem = slot_problem(slot_at, req.needed_by if req else None)
    if problem:
        raise HTTPException(400, problem)

    alert.status = DonorAlertStatus.ACCEPTED.value
    appt = Appointment(
        donor_alert_id=alert.id,
        blood_centre_id=blood_centre_id,
        slot_at=slot_at,
        status="Booked",
    )
    db.add(appt)
    db.flush()
    if req and req.status == RequestStatus.DONOR_OUTREACH.value:
        set_request_status(db, req, RequestStatus.AWAITING_DONOR_UNITS.value)
    if req:
        stop_extra_invites(db, req)
    log_action(
        db,
        actor_id=user.id,
        action="donor.alert.accept",
        entity_type="donor_alert",
        entity_id=alert.id,
        meta={"request": req.public_code, "centre": centre.name},
        hospital_id=req.hospital_id,
    )
    db.commit()
    db.refresh(appt)
    return {
        "alert_id": alert.id,
        "appointment_id": appt.id,
        "status": appt.status,
        "blood_centre_name": centre.name,
        "slot_at": slot_at.isoformat(),
    }


def cancel_donor_appointment(db: Session, user: User, appointment_id: int) -> Appointment:
    donor = db.query(Donor).filter(Donor.user_id == user.id).first()
    if not donor:
        raise HTTPException(404, "Donor profile not found")
    appointment = db.query(Appointment).filter(Appointment.id == appointment_id).first()
    if not appointment:
        raise HTTPException(404, "Appointment not found")
    alert = db.query(DonorAlert).filter(DonorAlert.id == appointment.donor_alert_id, DonorAlert.donor_id == donor.id).first()
    if not alert:
        raise HTTPException(403, "Appointment belongs to another donor")
    if appointment.status != "Booked":
        raise HTTPException(400, f"Appointment is {appointment.status}")
    appointment.status = "Cancelled"
    req = db.query(Request).filter(Request.id == alert.request_id).first()
    if req:
        maybe_next_donor_wave(db, req, actor_id=user.id)
    log_action(
        db,
        actor_id=user.id,
        action="donor.appointment.cancel",
        entity_type="appointment",
        entity_id=appointment.id,
        meta={"request": req.public_code} if req else None,
        hospital_id=req.hospital_id if req else None,
    )
    db.commit()
    db.refresh(appointment)
    return appointment


def decline_donor_alert(db: Session, user: User, alert_id: int) -> DonorAlert:
    donor = db.query(Donor).filter(Donor.user_id == user.id).first()
    if not donor:
        raise HTTPException(404, "Donor profile not found")
    alert = db.query(DonorAlert).filter(DonorAlert.id == alert_id, DonorAlert.donor_id == donor.id).first()
    if not alert:
        raise HTTPException(404, "Invitation not found")
    if alert.status != DonorAlertStatus.INVITED.value:
        raise HTTPException(400, f"Invitation is {alert.status}")
    alert.status = DonorAlertStatus.DECLINED.value
    req = db.query(Request).filter(Request.id == alert.request_id).first()
    if req:
        maybe_next_donor_wave(db, req, actor_id=user.id)
    log_action(
        db,
        actor_id=user.id,
        action="donor.alert.decline",
        entity_type="donor_alert",
        entity_id=alert.id,
        meta={"request": req.public_code} if req else None,
        hospital_id=req.hospital_id if req else None,
    )
    db.commit()
    db.refresh(alert)
    return alert


def set_donor_consent(db: Session, user: User, consent: bool) -> Donor:
    """Withdrawing consent closes this donor's open invitations and booked appointments."""
    donor = get_donor_for_user(db, user.id)
    if donor.consent == consent:
        return donor
    donor.consent = consent
    donor.consent_version = "dpdp-2023-v1"
    donor.consent_recorded_at = datetime.now(timezone.utc)
    closed = 0 if consent else _close_donor_commitments(db, user, donor)
    log_action(
        db,
        actor_id=user.id,
        action="donor.consent.grant" if consent else "donor.consent.withdraw",
        entity_type="donor",
        entity_id=user.id,
        meta={"consent_version": donor.consent_version} if consent else {"closed": closed},
    )
    db.commit()
    db.refresh(donor)
    return donor


def _close_donor_commitments(db: Session, user: User, donor: Donor) -> int:
    closed = 0
    affected: set[int] = set()
    alerts = db.query(DonorAlert).filter(
        DonorAlert.donor_id == donor.id,
        DonorAlert.status.in_([DonorAlertStatus.INVITED.value, DonorAlertStatus.ACCEPTED.value]),
    )
    for alert in alerts.all():
        if alert.status == DonorAlertStatus.INVITED.value:
            alert.status = DonorAlertStatus.DECLINED.value
        else:
            appointment = (
                db.query(Appointment)
                .filter(Appointment.donor_alert_id == alert.id, Appointment.status == "Booked")
                .first()
            )
            if not appointment:
                continue
            appointment.status = "Cancelled"
        closed += 1
        affected.add(alert.request_id)
    db.flush()
    for request_id in affected:
        req = db.get(Request, request_id)
        if req:
            maybe_next_donor_wave(db, req, actor_id=user.id)
    return closed
