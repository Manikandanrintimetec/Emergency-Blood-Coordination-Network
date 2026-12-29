from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.enums import (
    AppointmentStatus,
    Priority,
    ReservationStatus,
    ScreeningDecision,
    TransferStatus,
    UnitStatus,
)
from app.models import (
    Appointment,
    AuditLog,
    BloodUnit,
    Donation,
    Donor,
    DonorAlert,
    DonorScreening,
    Request,
    Reservation,
    Transfer,
    UnitTestResult,
    User,
)
from app.services.audit_service import log_action
from app.services.config_service import get_or_create_config, hospital_stock_is_fresh
from app.rules.compatibility import unit_matches
from app.rules.donor_rules import request_is_open
from app.rules.holds import donor_hold_deadline, hold_deadline
from app.rules.matching import unit_is_offerable
from app.services.escalation_service import cancel_open_offers
from app.services.request_service import recount_shortage


_MEASUREMENTS = ("weight_kg", "systolic_bp", "diastolic_bp", "pulse_bpm", "temperature_c")


def checkin_measurements(appointment: Appointment) -> dict | None:
    values = {name: getattr(appointment, name) for name in _MEASUREMENTS}
    return values if any(value is not None for value in values.values()) else None


def list_appointments(db: Session, user: User) -> list[dict]:
    """Appointments at this blood centre that still need a step from staff."""
    rows = (
        db.query(Appointment, DonorAlert, Donor, Request)
        .join(DonorAlert, DonorAlert.id == Appointment.donor_alert_id)
        .join(Donor, Donor.id == DonorAlert.donor_id)
        .join(Request, Request.id == DonorAlert.request_id)
        .filter(
            Appointment.blood_centre_id == user.hospital_id,
            Appointment.status.in_(
                [AppointmentStatus.BOOKED.value, AppointmentStatus.CHECKED_IN.value, AppointmentStatus.COMPLETED.value]
            ),
        )
        .order_by(Appointment.slot_at)
        .all()
    )
    result = []
    for appointment, _alert, donor, req in rows:
        unit = (
            db.query(BloodUnit)
            .join(Donation, Donation.id == BloodUnit.donation_id)
            .filter(Donation.appointment_id == appointment.id)
            .first()
        )
        if appointment.status == AppointmentStatus.COMPLETED.value and (
            not unit or unit.status != UnitStatus.QUARANTINED.value
        ):
            continue
        screening = db.query(DonorScreening).filter(DonorScreening.appointment_id == appointment.id).first()
        result.append(
            {
                "id": appointment.id,
                "status": appointment.status,
                "slot_at": appointment.slot_at,
                "donor_name": donor.user.full_name if donor.user else None,
                "blood_group": donor.blood_group,
                "request_code": req.public_code,
                "screening": screening.decision if screening else None,
                "measurements": checkin_measurements(appointment),
                "unit_code": unit.unit_code if unit else None,
                "unit_status": unit.status if unit else None,
            }
        )
    return result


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


def check_in(db: Session, user: User, appointment_id: int, measurements: dict | None = None) -> Appointment:
    appointment = _appointment_for_centre(db, user, appointment_id)
    if appointment.status != AppointmentStatus.BOOKED.value:
        raise HTTPException(400, f"Appointment is {appointment.status}")
    for name, value in (measurements or {}).items():
        setattr(appointment, name, value)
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
    identity_verified: bool,
) -> DonorScreening:
    appt = _appointment_for_centre(db, user, appointment_id)
    if appt.status != AppointmentStatus.CHECKED_IN.value:
        raise HTTPException(400, "Check the donor in before screening")
    if db.query(DonorScreening).filter(DonorScreening.appointment_id == appointment_id).first():
        raise HTTPException(400, "Screening already recorded")
    if decision == ScreeningDecision.ELIGIBLE.value and not identity_verified:
        raise HTTPException(400, "Identity must be verified before a donor is marked eligible")
    if decision == ScreeningDecision.ELIGIBLE.value and not questionnaire_complete:
        raise HTTPException(400, "The questionnaire must be complete before a donor is marked eligible")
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
    log_action(
        db,
        actor_id=user.id,
        action="donation.screening",
        entity_type="appointment",
        entity_id=appointment_id,
        meta={"decision": decision},
    )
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
    if appt.status != AppointmentStatus.CHECKED_IN.value:
        raise HTTPException(400, f"Appointment is {appt.status}")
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
    if unit.status != UnitStatus.QUARANTINED.value:
        raise HTTPException(400, "Test results can only be recorded for a quarantined unit")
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
    log_action(
        db,
        actor_id=user.id,
        action="unit.test_results",
        entity_type="blood_unit",
        entity_id=unit_code,
        meta={"passed": bool(grouping_ok and infection_screen_ok)},
    )
    db.commit()
    db.refresh(result)
    return result


def reserve_available_unit(db: Session, user: User, request_id: int, unit_code: str) -> dict:
    """Reserve an already cleared unit for a request. Used by POST /requests/{id}/reservations."""
    req = db.execute(select(Request).where(Request.id == request_id).with_for_update()).scalar_one_or_none()
    if not req:
        raise HTTPException(404, "Request not found")
    if req.hospital_id != user.hospital_id:
        raise HTTPException(403, "Not your hospital request")
    unit = db.execute(select(BloodUnit).where(BloodUnit.unit_code == unit_code).with_for_update()).scalar_one_or_none()
    if not unit:
        raise HTTPException(404, "Unit not found")
    if unit.hospital_id != user.hospital_id:
        raise HTTPException(403, "Unit belongs to another hospital")
    if not unit_is_offerable(unit):
        raise HTTPException(400, "Only an available cleared unit can be reserved")
    if not hospital_stock_is_fresh(db, unit.hospital_id):
        raise HTTPException(400, "Hospital stock is not fresh enough to reserve")
    if req.remaining_shortage <= 0:
        raise HTTPException(400, "Shortage already fulfilled")
    if not request_is_open(req):
        raise HTTPException(400, f"Request is {req.status}")
    if not unit_matches(
        req.blood_group, req.component, unit.blood_group, unit.component, bool(req.allow_compatible_substitution)
    ):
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
    try:
        db.flush()
        recount_shortage(db, req)
        if req.remaining_shortage == 0:
            cancel_open_offers(db, req.id)
        log_action(
            db,
            actor_id=user.id,
            action="request.reserve_unit",
            entity_type="request",
            entity_id=req.public_code,
            meta={"unit": unit_code},
        )
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Unit already reserved")
    return {"request_id": req.id, "unit_code": unit_code, "remaining_shortage": req.remaining_shortage}


def _can_take_unit(req: Request, unit: BloodUnit) -> bool:
    return (
        request_is_open(req)
        and req.remaining_shortage > 0
        and unit_matches(
            req.blood_group, req.component, unit.blood_group, unit.component, bool(req.allow_compatible_substitution)
        )
    )


def _clearance_target(db: Session, user: User, unit: BloodUnit, request_id: int | None) -> Request | None:
    """The invitation's request by default. A chosen request must be that one or belong to this hospital."""
    linked = _request_for_unit(db, unit)
    if request_id is None or (linked and linked.id == request_id):
        return linked
    chosen = db.get(Request, request_id)
    if not chosen:
        raise HTTPException(404, "Request not found")
    if chosen.hospital_id != user.hospital_id:
        raise HTTPException(403, "Choose a request from your own hospital")
    if not _can_take_unit(chosen, unit):
        raise HTTPException(400, "That request is not open for this blood group and component")
    return chosen


def _cleared_since_last_test(db: Session, unit_code: str) -> bool:
    """A unit quarantined again after clearance needs fresh results."""
    last = (
        db.query(AuditLog.action)
        .filter(
            AuditLog.entity_type == "blood_unit",
            AuditLog.entity_id == unit_code,
            AuditLog.action.in_(("unit.test_results", "unit.test_clearance")),
        )
        .order_by(AuditLog.id.desc())
        .first()
    )
    return last is not None and last[0] == "unit.test_clearance"


def clear_unit_and_reserve(db: Session, user: User, unit_code: str, request_id: int | None = None) -> dict:
    unit = _unit_for_hospital(db, user, unit_code)
    if unit.status != UnitStatus.QUARANTINED.value:
        raise HTTPException(400, "Only quarantined units can be cleared")
    if unit.expires_at < date.today():
        raise HTTPException(400, "An expired unit cannot be cleared")
    latest = (
        db.query(UnitTestResult)
        .filter(UnitTestResult.unit_id == unit.id)
        .order_by(UnitTestResult.created_at.desc(), UnitTestResult.id.desc())
        .first()
    )
    if not latest or not (latest.grouping_ok and latest.infection_screen_ok):
        raise HTTPException(400, "Passing test results required")
    if _cleared_since_last_test(db, unit_code):
        raise HTTPException(400, "Record new test results before clearing this unit again")

    req = _clearance_target(db, user, unit, request_id)
    request_id = req.id if req else None
    unit.status = UnitStatus.AVAILABLE.value
    reserved = False
    if req:
        if _can_take_unit(req, unit) and hospital_stock_is_fresh(db, unit.hospital_id):
            cfg = get_or_create_config(db)
            unit.status = UnitStatus.RESERVED.value
            reservation = Reservation(
                request_id=req.id,
                unit_id=unit.id,
                hospital_id=unit.hospital_id,
                status=ReservationStatus.ACTIVE.value,
                hold_expires_at=(
                    hold_deadline(req.priority, cfg, req.needed_by)
                    if req.priority == Priority.CRITICAL.value
                    else donor_hold_deadline(cfg, req.needed_by)
                ),
            )
            db.add(reservation)
            db.flush()
            if unit.hospital_id != req.hospital_id:
                db.add(
                    Transfer(
                        reservation_id=reservation.id,
                        from_hospital_id=unit.hospital_id,
                        to_hospital_id=req.hospital_id,
                        status=TransferStatus.PENDING_DISPATCH.value,
                    )
                )
            recount_shortage(db, req)
            if req.remaining_shortage == 0:
                cancel_open_offers(db, req.id)
            reserved = True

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
