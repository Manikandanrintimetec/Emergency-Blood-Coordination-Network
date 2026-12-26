from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy.orm import Session, joinedload

from app.core.enums import DonorAlertStatus, RequestStatus, UnitStatus
from app.models import Appointment, BloodUnit, Donation, Donor, DonorAlert, Hospital, Request, User
from app.notifications.factory import build_notifier
from app.rules.donor_rules import donor_outreach_allowed, invite_count_for_shortage
from app.rules.pincode import distance_km
from app.services.audit_service import log_action
from app.services.config_service import get_or_create_config
from app.services.donor_service import eligibility_precheck
from app.services.status_service import set_request_status

_LIVE_APPOINTMENT = ("Booked", "Checked in")


def pipeline_count(db: Session, request_id: int) -> int:
    """Booked intents plus collected units that were not discarded. Not stock."""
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
        if unit and unit.status != UnitStatus.DISCARDED.value:
            count += 1
    return count


def stop_extra_invites(db: Session, req: Request) -> None:
    if req.remaining_shortage > 0 and pipeline_count(db, req.id) < req.remaining_shortage:
        return
    invited = (
        db.query(DonorAlert)
        .filter(DonorAlert.request_id == req.id, DonorAlert.status == DonorAlertStatus.INVITED.value)
        .all()
    )
    for alert in invited:
        alert.status = DonorAlertStatus.EXPIRED.value


def maybe_next_donor_wave(db: Session, req: Request, actor_id: int | None = None) -> list[DonorAlert]:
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
    eligible: list[tuple[float, Donor]] = []
    for donor in candidates:
        if invite_counts[donor.id] >= 2:
            continue
        if not eligibility_precheck(donor)["eligible_for_invite"]:
            continue
        exists = (
            db.query(DonorAlert)
            .filter(DonorAlert.request_id == req.id, DonorAlert.donor_id == donor.id)
            .first()
        )
        if exists:
            continue
        dist = 10_000.0
        if hospital:
            dist = distance_km(hospital.latitude, hospital.longitude, donor.home_pincode)
        eligible.append((dist, donor))
    eligible.sort(key=lambda item: item[0])

    gap = max(req.remaining_shortage - pipeline_count(db, req.id), 0)
    if gap <= 0:
        stop_extra_invites(db, req)
        return []
    need = min(invite_count_for_shortage(gap), len(eligible))
    picked = [donor for _dist, donor in eligible[:need]]
    notifier = build_notifier(db)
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

    if alerts and req.status != RequestStatus.AWAITING_DONOR_UNITS.value:
        set_request_status(db, req, RequestStatus.DONOR_OUTREACH.value)
    log_action(
        db,
        actor_id=actor_id,
        action="donor.outreach.start",
        entity_type="request",
        entity_id=req.public_code,
        meta={"invited": len(alerts), "shortage": req.remaining_shortage},
    )
    db.flush()
    return alerts


def accept_donor_alert(db: Session, user: User, alert_id: int, blood_centre_id: int, slot_at: datetime):
    donor = db.query(Donor).filter(Donor.user_id == user.id).first()
    if not donor:
        raise HTTPException(404, "Donor profile not found")
    alert = db.query(DonorAlert).filter(DonorAlert.id == alert_id, DonorAlert.donor_id == donor.id).first()
    if not alert:
        raise HTTPException(404, "Invitation not found")
    if alert.status != DonorAlertStatus.INVITED.value:
        raise HTTPException(400, f"Invitation is {alert.status}")
    centre = db.query(Hospital).filter(Hospital.id == blood_centre_id, Hospital.is_blood_centre.is_(True)).first()
    if not centre:
        raise HTTPException(404, "Blood centre not found")

    alert.status = DonorAlertStatus.ACCEPTED.value
    appt = Appointment(
        donor_alert_id=alert.id,
        blood_centre_id=blood_centre_id,
        slot_at=slot_at,
        status="Booked",
    )
    db.add(appt)
    db.flush()
    req = db.query(Request).filter(Request.id == alert.request_id).first()
    if req and req.status == RequestStatus.DONOR_OUTREACH.value:
        set_request_status(db, req, RequestStatus.AWAITING_DONOR_UNITS.value)
    if req:
        stop_extra_invites(db, req)
    log_action(db, actor_id=user.id, action="donor.alert.accept", entity_type="donor_alert", entity_id=alert.id)
    db.commit()
    db.refresh(appt)
    return {"alert_id": alert.id, "appointment_id": appt.id, "status": appt.status}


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
    log_action(db, actor_id=user.id, action="donor.appointment.cancel", entity_type="appointment", entity_id=appointment.id)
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
    alert.status = DonorAlertStatus.DECLINED.value
    req = db.query(Request).filter(Request.id == alert.request_id).first()
    if req:
        maybe_next_donor_wave(db, req, actor_id=user.id)
    log_action(db, actor_id=user.id, action="donor.alert.decline", entity_type="donor_alert", entity_id=alert.id)
    db.commit()
    db.refresh(alert)
    return alert
