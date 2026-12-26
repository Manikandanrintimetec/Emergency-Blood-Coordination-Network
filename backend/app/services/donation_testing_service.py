from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.enums import AppointmentStatus, RequestStatus, ReservationStatus, ScreeningDecision, UnitStatus
from app.models import (
    Appointment,
    BloodUnit,
    Donation,
    Donor,
    DonorAlert,
    DonorScreening,
    Request,
    Reservation,
    UnitTestResult,
    User,
)
from app.services.audit_service import log_action
from app.services.config_service import get_or_create_config
from app.rules.holds import hold_deadline
from app.services.request_service import recount_shortage


def _appointment_for_centre(db: Session, user: User, appointment_id: int) -> Appointment:
    appointment = db.query(Appointment).filter(Appointment.id == appointment_id).first()
    if not appointment:
        raise HTTPException(404, "Appointment not found")
    if appointment.blood_centre_id != user.hospital_id:
        raise HTTPException(403, "Appointment belongs to another blood centre")
    return appointment


def _unit_for_hospital(db: Session, user: User, unit_code: str) -> BloodUnit:
    unit = db.query(BloodUnit).filter(BloodUnit.unit_code == unit_code).first()
    if not unit:
        raise HTTPException(404, "Unit not found")
    if unit.hospital_id != user.hospital_id:
        raise HTTPException(403, "Unit belongs to another hospital")
    return unit


def _request_for_appointment(db: Session, appointment: Appointment) -> Request | None:
    alert = db.query(DonorAlert).filter(DonorAlert.id == appointment.donor_alert_id).first()
    if not alert:
        return None
    return db.query(Request).filter(Request.id == alert.request_id).first()


def _request_for_unit(db: Session, unit: BloodUnit) -> Request | None:
    if not unit.donation_id:
        return None
    donation = db.query(Donation).filter(Donation.id == unit.donation_id).first()
    if not donation:
        return None
    appointment = db.query(Appointment).filter(Appointment.id == donation.appointment_id).first()
    if not appointment:
        return None
    return _request_for_appointment(db, appointment)


def check_in(db: Session, user: User, appointment_id: int) -> Appointment:
    appointment = _appointment_for_centre(db, user, appointment_id)
    if appointment.status != AppointmentStatus.BOOKED.value:
        raise HTTPException(400, f"Appointment is {appointment.status}")
    appointment.status = AppointmentStatus.CHECKED_IN.value
    log_action(db, actor_id=user.id, action="donation.check_in", entity_type="appointment", entity_id=appointment_id)
    db.commit()
    db.refresh(appointment)
    return appointment


def mark_no_show(db: Session, user: User, appointment_id: int) -> Appointment:
    appointment = _appointment_for_centre(db, user, appointment_id)
    if appointment.status not in {AppointmentStatus.BOOKED.value, AppointmentStatus.CHECKED_IN.value}:
        raise HTTPException(400, f"Appointment is {appointment.status}")
    appointment.status = AppointmentStatus.NO_SHOW.value
    req = _request_for_appointment(db, appointment)
    if req:
        from app.services.donor_outreach_service import maybe_next_donor_wave

        maybe_next_donor_wave(db, req, actor_id=user.id)
    log_action(db, actor_id=user.id, action="donation.no_show", entity_type="appointment", entity_id=appointment_id)
    db.commit()
    db.refresh(appointment)
    return appointment


def record_screening(
    db: Session,
    user: User,
    appointment_id: int,
    *,
    questionnaire_complete: bool,
    haemoglobin_g_dl: float,
    decision: str,
    identity_verified: bool = True,
) -> DonorScreening:
    appt = _appointment_for_centre(db, user, appointment_id)
    if appt.status != AppointmentStatus.CHECKED_IN.value:
        raise HTTPException(400, "Check the donor in before screening")
    if db.query(DonorScreening).filter(DonorScreening.appointment_id == appointment_id).first():
        raise HTTPException(400, "Screening already recorded")
    if decision == ScreeningDecision.ELIGIBLE.value and not identity_verified:
        raise HTTPException(400, "Identity must be verified before a donor is marked eligible")
    screening = DonorScreening(
        appointment_id=appointment_id,
        questionnaire_complete=questionnaire_complete,
        identity_verified=identity_verified,
        haemoglobin_g_dl=haemoglobin_g_dl,
        decision=decision,
        decided_by_id=user.id,
    )
    db.add(screening)
    if decision != ScreeningDecision.ELIGIBLE.value:
        appt.status = AppointmentStatus.CANCELLED.value
        req = _request_for_appointment(db, appt)
        if req and req.remaining_shortage > 0:
            from app.services.donor_outreach_service import maybe_next_donor_wave

            maybe_next_donor_wave(db, req, actor_id=user.id)
    log_action(db, actor_id=user.id, action="donation.screening", entity_type="appointment", entity_id=appointment_id)
    db.commit()
    db.refresh(screening)
    return screening


def collect_donation(db: Session, user: User, appointment_id: int, unit_code: str) -> BloodUnit:
    if not user.hospital_id:
        raise HTTPException(400, "Officer must belong to a blood centre hospital")
    appt = _appointment_for_centre(db, user, appointment_id)
    screening = db.query(DonorScreening).filter(DonorScreening.appointment_id == appointment_id).first()
    if not screening or screening.decision != ScreeningDecision.ELIGIBLE.value:
        raise HTTPException(400, "Donor not cleared at screening")
    if not screening.identity_verified:
        raise HTTPException(400, "Identity was not verified at screening")
    if db.query(BloodUnit).filter(BloodUnit.unit_code == unit_code).first():
        raise HTTPException(400, "Unit code already exists")

    alert = db.query(DonorAlert).filter(DonorAlert.id == appt.donor_alert_id).first()
    donor = db.query(Donor).filter(Donor.id == alert.donor_id).first()
    req = db.query(Request).filter(Request.id == alert.request_id).first()

    donation = Donation(
        appointment_id=appointment_id,
        donor_id=donor.id,
        hospital_id=user.hospital_id,
    )
    db.add(donation)
    db.flush()
    unit = BloodUnit(
        unit_code=unit_code,
        hospital_id=user.hospital_id,
        blood_group=donor.blood_group,
        component=req.component if req else "RED_CELLS",
        expires_at=date.today() + timedelta(days=35),
        status=UnitStatus.QUARANTINED.value,
        donation_id=donation.id,
    )
    db.add(unit)
    appt.status = AppointmentStatus.COMPLETED.value
    donor.last_donation_date = date.today()
    log_action(db, actor_id=user.id, action="donation.collect", entity_type="blood_unit", entity_id=unit_code)
    db.commit()
    db.refresh(unit)
    return unit


def record_test_results(
    db: Session,
    user: User,
    unit_code: str,
    *,
    grouping_ok: bool,
    infection_screen_ok: bool,
    notes: str | None = None,
) -> UnitTestResult:
    unit = _unit_for_hospital(db, user, unit_code)
    result = UnitTestResult(
        unit_id=unit.id,
        grouping_ok=grouping_ok,
        infection_screen_ok=infection_screen_ok,
        notes=notes,
        recorded_by_id=user.id,
    )
    db.add(result)
    if not (grouping_ok and infection_screen_ok):
        unit.status = UnitStatus.DISCARDED.value
        req = _request_for_unit(db, unit)
        if req and req.remaining_shortage > 0:
            from app.services.donor_outreach_service import maybe_next_donor_wave

            maybe_next_donor_wave(db, req, actor_id=user.id)
    log_action(db, actor_id=user.id, action="unit.test_results", entity_type="blood_unit", entity_id=unit_code)
    db.commit()
    db.refresh(result)
    return result


def reserve_available_unit(db: Session, user: User, request_id: int, unit_code: str) -> dict:
    """Reserve an already cleared unit for a request. Used by POST /requests/{id}/reservations."""
    unit = _unit_for_hospital(db, user, unit_code)
    if unit.status != UnitStatus.AVAILABLE.value:
        raise HTTPException(400, "Only an available cleared unit can be reserved")
    req = db.query(Request).filter(Request.id == request_id).first()
    if not req:
        raise HTTPException(404, "Request not found")
    if req.hospital_id != user.hospital_id:
        raise HTTPException(403, "Not your hospital request")
    if req.remaining_shortage <= 0:
        raise HTTPException(400, "Shortage already fulfilled")
    if req.blood_group != unit.blood_group or req.component != unit.component:
        raise HTTPException(400, "Unit does not match the request")
    cfg = get_or_create_config(db)
    unit.status = UnitStatus.RESERVED.value
    db.add(
        Reservation(
            request_id=req.id,
            unit_id=unit.id,
            hospital_id=unit.hospital_id,
            status=ReservationStatus.ACTIVE.value,
            hold_expires_at=hold_deadline(req.priority, cfg, req.needed_by),
        )
    )
    recount_shortage(db, req)
    log_action(db, actor_id=user.id, action="request.reserve_unit", entity_type="request", entity_id=req.public_code)
    db.commit()
    return {"request_id": req.id, "unit_code": unit_code, "remaining_shortage": req.remaining_shortage}


def clear_unit_and_reserve(db: Session, user: User, unit_code: str, request_id: int | None = None) -> dict:
    unit = _unit_for_hospital(db, user, unit_code)
    if unit.status != UnitStatus.QUARANTINED.value:
        raise HTTPException(400, "Only quarantined units can be cleared")
    latest = (
        db.query(UnitTestResult)
        .filter(UnitTestResult.unit_id == unit.id)
        .order_by(UnitTestResult.created_at.desc())
        .first()
    )
    if not latest or not (latest.grouping_ok and latest.infection_screen_ok):
        raise HTTPException(400, "Passing test results required")

    unit.status = UnitStatus.AVAILABLE.value
    reserved = False
    if request_id is None:
        linked = _request_for_unit(db, unit)
        request_id = linked.id if linked else None
    if request_id:
        req = db.query(Request).filter(Request.id == request_id).first()
        open_request = req and req.status not in {
            RequestStatus.CLOSED.value,
            RequestStatus.CANCELLED.value,
            RequestStatus.REJECTED.value,
            RequestStatus.EXPIRED.value,
        }
        if (
            open_request
            and req.remaining_shortage > 0
            and req.blood_group == unit.blood_group
            and req.component == unit.component
        ):
            cfg = get_or_create_config(db)
            unit.status = UnitStatus.RESERVED.value
            db.add(
                Reservation(
                    request_id=req.id,
                    unit_id=unit.id,
                    hospital_id=unit.hospital_id,
                    status=ReservationStatus.ACTIVE.value,
                    hold_expires_at=hold_deadline(req.priority, cfg, req.needed_by),
                )
            )
            recount_shortage(db, req)
            reserved = True
        elif req and req.remaining_shortage <= 0:
            # request closed — unit stays Available at centre
            reserved = False

    log_action(
        db,
        actor_id=user.id,
        action="unit.test_clearance",
        entity_type="blood_unit",
        entity_id=unit_code,
        meta={"reserved": reserved, "request_id": request_id},
    )
    db.commit()
    return {"unit_code": unit_code, "status": unit.status, "reserved_for_request": reserved}
