from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.enums import AppointmentStatus, DonorAlertStatus, RoleName, ScreeningDecision
from app.core.security import hash_password
from app.models import Appointment, Donation, Donor, DonorAlert, DonorScreening, NetworkConfig, User, UserRole
from app.rules.donor_rules import deferral_reason
from app.rules.pincode import donor_point, pincode_format_ok
from app.services.audit_service import log_action
from app.services.config_service import get_or_create_config


DPDP_CONSENT_VERSION = "dpdp-2023-v1"


def _checked_pincode(value: str) -> str:
    pincode = value.strip()
    if not pincode_format_ok(pincode):
        raise HTTPException(400, "Enter a 6-digit PIN code")
    if donor_point(pincode) is None:
        raise HTTPException(400, "We could not find this PIN code. Check it and try again")
    return pincode


def _checked_last_donation(value: date | None, recorded: date | None = None) -> date | None:
    if value is not None and value > date.today():
        raise HTTPException(400, "Last donation date cannot be in the future")
    # One day of slack covers the gap between the UTC collection time and the local date.
    if recorded and (value is None or value < recorded - timedelta(days=1)):
        raise HTTPException(400, f"A donation was recorded on {recorded.isoformat()}. Choose that date or later")
    return value


def _check_age(age: int, cfg: NetworkConfig) -> None:
    if age < cfg.donor_min_age or age > cfg.donor_max_age:
        raise HTTPException(400, f"Age must be between {cfg.donor_min_age} and {cfg.donor_max_age}")


def _check_weight(weight_kg: float, cfg: NetworkConfig) -> None:
    if weight_kg < cfg.donor_min_weight_kg:
        raise HTTPException(400, f"Weight must be at least {cfg.donor_min_weight_kg} kg")


def register_donor(
    db: Session,
    *,
    email: str,
    full_name: str,
    password: str,
    blood_group: str,
    home_pincode: str,
    age: int,
    weight_kg: float,
    consent: bool,
    last_donation_date: date | None = None,
) -> Donor:
    if not consent:
        raise HTTPException(400, "Consent is required")
    cfg = get_or_create_config(db)
    _check_age(age, cfg)
    _check_weight(weight_kg, cfg)
    home_pincode = _checked_pincode(home_pincode)
    last_donation_date = _checked_last_donation(last_donation_date)
    if db.query(User).filter(User.email == email.lower()).first():
        raise HTTPException(400, "Email already registered")
    user = User(
        email=email.lower(),
        full_name=full_name,
        hashed_password=hash_password(password),
        hospital_id=None,
    )
    db.add(user)
    db.flush()
    db.add(UserRole(user_id=user.id, role=RoleName.DONOR.value))
    donor = Donor(
        user_id=user.id,
        blood_group=blood_group,
        home_pincode=home_pincode,
        age=age,
        weight_kg=weight_kg,
        last_donation_date=last_donation_date,
        available=True,
        consent=True,
        consent_version=DPDP_CONSENT_VERSION,
        consent_recorded_at=datetime.now(timezone.utc),
    )
    db.add(donor)
    log_action(
        db,
        actor_id=user.id,
        action="donor.register",
        entity_type="donor",
        entity_id=user.id,
        meta={"consent_version": DPDP_CONSENT_VERSION},
    )
    db.commit()
    db.refresh(donor)
    return donor


def get_donor_for_user(db: Session, user_id: int) -> Donor:
    donor = db.query(Donor).filter(Donor.user_id == user_id).first()
    if not donor:
        raise HTTPException(404, "Donor profile not found")
    return donor


def update_donor_profile(
    db: Session,
    user: User,
    *,
    blood_group: str | None = None,
    home_pincode: str | None = None,
    age: int | None = None,
    weight_kg: float | None = None,
    last_donation_date: date | None = None,
    available: bool | None = None,
    clear_last_donation: bool = False,
) -> Donor:
    donor = get_donor_for_user(db, user.id)
    if home_pincode is not None:
        home_pincode = _checked_pincode(home_pincode)
    if (last_donation_date is not None or clear_last_donation) and last_donation_date != donor.last_donation_date:
        history = donation_history(db, donor.id)
        recorded = history[0].collected_at.date() if history else None
        donor.last_donation_date = _checked_last_donation(last_donation_date, recorded)
    if blood_group is not None:
        donor.blood_group = blood_group
    if home_pincode is not None:
        donor.home_pincode = home_pincode
    cfg = get_or_create_config(db)
    if age is not None:
        _check_age(age, cfg)
        donor.age = age
    if weight_kg is not None:
        _check_weight(weight_kg, cfg)
        donor.weight_kg = weight_kg
    if available is not None:
        donor.available = available
    db.commit()
    db.refresh(donor)
    return donor


def active_deferrals(db: Session, donor_id: int | None = None) -> dict[int, str]:
    """Donors still held back by a screening deferral, with the reason."""
    query = (
        db.query(DonorAlert.donor_id, DonorScreening.decision, DonorScreening.created_at)
        .join(Appointment, Appointment.donor_alert_id == DonorAlert.id)
        .join(DonorScreening, DonorScreening.appointment_id == Appointment.id)
        .filter(DonorScreening.decision != ScreeningDecision.ELIGIBLE.value)
    )
    if donor_id is not None:
        query = query.filter(DonorAlert.donor_id == donor_id)
    temporary_days = get_or_create_config(db).temporary_deferral_days
    found: dict[int, str] = {}
    for owner, decision, decided_at in query.order_by(DonorScreening.created_at):
        reason = deferral_reason(decision, decided_at, temporary_days)
        if reason and (owner not in found or decision == ScreeningDecision.PERMANENT_DEFERRAL.value):
            found[owner] = reason
    return found


def eligibility_precheck(donor: Donor, deferral: str | None, cfg: NetworkConfig) -> dict:
    """Pre-check only — final eligibility is medical officer decision."""
    reasons: list[str] = []
    ok = True
    if deferral:
        ok = False
        reasons.append(deferral)
    if not donor.available:
        ok = False
        reasons.append("Marked unavailable")
    if not donor.consent:
        ok = False
        reasons.append("Consent missing")
    if donor_point(donor.home_pincode) is None:
        ok = False
        reasons.append("Update your PIN code so nearby hospitals can find you")
    if donor.age is None:
        ok = False
        reasons.append("Age not recorded")
    elif donor.age < cfg.donor_min_age or donor.age > cfg.donor_max_age:
        ok = False
        reasons.append(f"Age outside {cfg.donor_min_age}–{cfg.donor_max_age}")
    if donor.weight_kg is None:
        ok = False
        reasons.append("Weight not recorded")
    elif donor.weight_kg < cfg.donor_min_weight_kg:
        ok = False
        reasons.append(f"Weight under {cfg.donor_min_weight_kg} kg")
    if donor.last_donation_date:
        if date.today() - donor.last_donation_date < timedelta(days=cfg.donor_min_gap_days):
            ok = False
            reasons.append(f"Last donation within {cfg.donor_min_gap_days} days")
    return {"eligible_for_invite": ok, "reasons": reasons}


def donation_history(db: Session, donor_id: int) -> list[Donation]:
    return db.query(Donation).filter(Donation.donor_id == donor_id).order_by(Donation.collected_at.desc()).all()


def export_donor_data(db: Session, user: User) -> dict:
    """DPDP data-principal export: returns personal & donation records without internal secrets."""
    donor = get_donor_for_user(db, user.id)
    deferral = active_deferrals(db, donor.id).get(donor.id)
    eligibility = eligibility_precheck(donor, deferral, get_or_create_config(db))
    alerts = db.query(DonorAlert).filter(DonorAlert.donor_id == donor.id).order_by(DonorAlert.created_at.desc()).all()
    alert_ids = [a.id for a in alerts]
    appointments = (
        db.query(Appointment).filter(Appointment.donor_alert_id.in_(alert_ids)).all() if alert_ids else []
    )
    donations = donation_history(db, donor.id)
    log_action(db, actor_id=user.id, action="donor.dpdp.export", entity_type="donor", entity_id=donor.id)
    db.commit()
    return {
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "account": {
            "email": user.email,
            "full_name": user.full_name,
            "mfa_enabled": bool(user.mfa_enabled),
            "created_at": user.created_at.isoformat() if user.created_at else None,
        },
        "donor_profile": {
            "blood_group": donor.blood_group,
            "home_pincode": donor.home_pincode,
            "age": donor.age,
            "weight_kg": donor.weight_kg,
            "last_donation_date": donor.last_donation_date.isoformat() if donor.last_donation_date else None,
            "available": donor.available,
            "consent": donor.consent,
            "consent_version": donor.consent_version,
            "consent_recorded_at": donor.consent_recorded_at.isoformat() if donor.consent_recorded_at else None,
        },
        "eligibility": eligibility,
        "invitations": [
            {"id": a.id, "request_id": a.request_id, "status": a.status, "created_at": a.created_at.isoformat()}
            for a in alerts
        ],
        "appointments": [
            {
                "id": ap.id,
                "blood_centre_id": ap.blood_centre_id,
                "slot_at": ap.slot_at.isoformat(),
                "status": ap.status,
            }
            for ap in appointments
        ],
        "donations": [
            {"id": d.id, "hospital_id": d.hospital_id, "collected_at": d.collected_at.isoformat()}
            for d in donations
        ],
    }


def erase_donor_data(db: Session, user: User) -> dict:
    """DPDP right to erasure: anonymizes personal identifiers while preserving clinical unit traceability."""
    donor = get_donor_for_user(db, user.id)
    donor.consent = False
    donor.available = False
    donor.home_pincode = "000000"
    donor.age = None
    donor.weight_kg = None
    user.full_name = f"Erased Donor #{donor.id}"
    user.email = f"erased-donor-{donor.id}@anonymized.invalid"
    user.is_active = False
    user.mfa_enabled = False

    alerts = db.query(DonorAlert).filter(DonorAlert.donor_id == donor.id).all()
    for alert in alerts:
        if alert.status == DonorAlertStatus.INVITED.value:
            alert.status = DonorAlertStatus.EXPIRED.value
        appt = db.query(Appointment).filter(Appointment.donor_alert_id == alert.id).first()
        if appt and appt.status == AppointmentStatus.BOOKED.value:
            appt.status = AppointmentStatus.CANCELLED.value

    log_action(db, actor_id=user.id, action="donor.dpdp.erase", entity_type="donor", entity_id=donor.id)
    db.commit()
    return {"erased": True, "donor_id": donor.id}
