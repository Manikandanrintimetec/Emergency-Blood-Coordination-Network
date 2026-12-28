"""Circle share links and pledges. A pledge is never stock; scheduling books a donation appointment."""

from __future__ import annotations

import re
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.enums import AppointmentStatus, DonorAlertStatus, HospitalStatus, PledgeStatus, RequestStatus
from app.core.security import decrypt_contact, encrypt_contact, hash_password
from app.models import Appointment, Donor, DonorAlert, DonorScreening, Hospital, Pledge, Request, ShareLink, User
from app.notifications.factory import build_notifier
from app.rules.donor_rules import as_utc, booking_slots, donor_outreach_allowed, request_is_open, slot_problem
from app.rules.geo import haversine_km
from app.services.audit_service import log_action
from app.services.config_service import get_or_create_config
from app.services.donor_outreach_service import extend_holds_for_donors, maybe_next_donor_wave, stop_extra_invites
from app.services.request_service import get_request
from app.services.status_service import set_request_status
from app.services.tracking_service import hash_token


def mask_pledge_contact(contact: str) -> str:
    if len(contact) <= 4:
        return "****"
    return contact[:2] + "***" + contact[-2:]


def _own_request(db: Session, user: User, request_id: int) -> Request:
    req = get_request(db, request_id)
    if req.hospital_id != user.hospital_id:
        raise HTTPException(403, "Not your hospital request")
    return req


def _link_expiry(db: Session, link: ShareLink, req: Request) -> datetime:
    if link.expires_at is not None:
        return as_utc(link.expires_at)
    ttl = timedelta(hours=get_or_create_config(db).tracking_link_ttl_hours)
    return min(as_utc(link.created_at) + ttl, as_utc(req.needed_by))


def enable_share_link(db: Session, user: User, request_id: int) -> dict:
    req = _own_request(db, user, request_id)
    now = datetime.now(timezone.utc)
    if not request_is_open(req) or req.remaining_shortage <= 0:
        raise HTTPException(400, "Only an open request with a shortage can be shared")
    if as_utc(req.needed_by) <= now:
        raise HTTPException(400, "The time this blood was needed has passed")
    for old in db.query(ShareLink).filter(ShareLink.request_id == req.id, ShareLink.enabled.is_(True)):
        old.enabled = False
    ttl = timedelta(hours=get_or_create_config(db).tracking_link_ttl_hours)
    expires_at = min(now + ttl, as_utc(req.needed_by))
    raw = secrets.token_urlsafe(20)
    db.add(ShareLink(request_id=req.id, token_hash=hash_token(raw), enabled=True, expires_at=expires_at))
    log_action(db, actor_id=user.id, action="share.enable", entity_type="request", entity_id=req.public_code)
    db.commit()
    return {"share_token": raw, "expires_at": expires_at, "note": "Pledges are not stock"}


def _active_link(db: Session, token: str) -> tuple[ShareLink, Request, datetime]:
    link = db.query(ShareLink).filter(ShareLink.token_hash == hash_token(token)).first()
    if not link:
        raise HTTPException(404, "Share link not found")
    req = db.get(Request, link.request_id)
    if not req:
        raise HTTPException(404, "Share link not found")
    expires_at = _link_expiry(db, link, req)
    if not link.enabled or expires_at <= datetime.now(timezone.utc):
        raise HTTPException(410, "This share link has expired")
    if not request_is_open(req) or req.remaining_shortage <= 0:
        raise HTTPException(410, "This request no longer needs pledges")
    return link, req, expires_at


def share_details(db: Session, token: str) -> dict:
    _link, req, expires_at = _active_link(db, token)
    return {
        "hospital_name": req.hospital.name,
        "blood_group": req.blood_group,
        "component": req.component,
        "units_needed": req.remaining_shortage,
        "needed_by": as_utc(req.needed_by),
        "expires_at": expires_at,
    }


def create_pledge(
    db: Session, token: str, *, name: str, contact: str, blood_group: str | None, consent: bool
) -> Pledge:
    link, req, _expires = _active_link(db, token)
    if not consent:
        raise HTTPException(400, "Agree to be contacted by the hospital before pledging")
    digits = re.sub(r"[\s()+-]", "", contact)
    if not digits.isdigit() or not 7 <= len(digits) <= 15:
        raise HTTPException(400, "Enter a phone number with 7 to 15 digits")
    pledge = Pledge(
        share_link_id=link.id,
        name=name,
        contact_masked=mask_pledge_contact(contact),
        contact_encrypted=encrypt_contact(contact),
        blood_group=blood_group,
        status=PledgeStatus.PLEDGED.value,
    )
    db.add(pledge)
    db.flush()
    build_notifier(db).notify(
        hospital_id=req.hospital_id,
        title=f"New pledge for {req.public_code}",
        body=f"A {blood_group or 'unknown group'} pledge was received. Open the request to contact the person.",
    )
    log_action(
        db,
        actor_id=None,
        action="pledge.create",
        entity_type="pledge",
        entity_id=pledge.id,
        meta={"request": req.public_code},
        hospital_id=req.hospital_id,
    )
    db.commit()
    db.refresh(pledge)
    return pledge


def list_pledges(db: Session, user: User, request_id: int) -> list[dict]:
    req = _own_request(db, user, request_id)
    rows = (
        db.query(Pledge, Appointment, Hospital.name)
        .join(ShareLink, Pledge.share_link_id == ShareLink.id)
        .outerjoin(Appointment, Appointment.id == Pledge.appointment_id)
        .outerjoin(Hospital, Hospital.id == Appointment.blood_centre_id)
        .filter(ShareLink.request_id == req.id)
        .order_by(Pledge.created_at.desc(), Pledge.id.desc())
        .all()
    )
    return [
        {
            "id": pledge.id,
            "name": pledge.name,
            "contact_masked": pledge.contact_masked,
            "contact_available": pledge.contact_encrypted is not None,
            "blood_group": pledge.blood_group,
            "status": pledge.status,
            "notes": pledge.notes,
            "appointment_id": appointment.id if appointment else None,
            "blood_centre_id": appointment.blood_centre_id if appointment else None,
            "can_rebook": _can_rebook(db, appointment),
            "appointment_status": appointment.status if appointment else None,
            "slot_at": as_utc(appointment.slot_at) if appointment else None,
            "blood_centre_name": centre_name,
        }
        for pledge, appointment, centre_name in rows
    ]


def _can_rebook(db: Session, appointment: Appointment | None) -> bool:
    """A cancelled or missed appointment can be booked again unless screening already decided."""
    if appointment is None:
        return False
    if appointment.status not in {AppointmentStatus.CANCELLED.value, AppointmentStatus.NO_SHOW.value}:
        return False
    return db.query(DonorScreening.id).filter(DonorScreening.appointment_id == appointment.id).first() is None


def _own_pledge(db: Session, user: User, pledge_id: int) -> tuple[Pledge, Request]:
    pledge = db.execute(select(Pledge).where(Pledge.id == pledge_id).with_for_update()).scalar_one_or_none()
    link = db.get(ShareLink, pledge.share_link_id) if pledge else None
    if not pledge or not link:
        raise HTTPException(404, "Pledge not found")
    req = db.execute(select(Request).where(Request.id == link.request_id).with_for_update()).scalar_one_or_none()
    if not req:
        raise HTTPException(404, "Pledge not found")
    if req.hospital_id != user.hospital_id:
        raise HTTPException(403, "Not your hospital request")
    return pledge, req


def reveal_pledge_contact(db: Session, user: User, pledge_id: int) -> str:
    pledge, req = _own_pledge(db, user, pledge_id)
    contact = decrypt_contact(pledge.contact_encrypted) if pledge.contact_encrypted else None
    if contact is None:
        raise HTTPException(404, "The full contact for this pledge is not available")
    log_action(
        db,
        actor_id=user.id,
        action="pledge.contact.view",
        entity_type="pledge",
        entity_id=pledge.id,
        meta={"request": req.public_code},
    )
    db.commit()
    return contact


def scheduling_options(db: Session, user: User, request_id: int) -> dict:
    req = _own_request(db, user, request_id)
    allowed, reason = donor_outreach_allowed(req, get_or_create_config(db))
    origin = req.hospital
    centres = (
        db.query(Hospital)
        .filter(Hospital.is_blood_centre.is_(True), Hospital.status == HospitalStatus.ACTIVE.value)
        .all()
    )
    centres.sort(key=lambda c: (haversine_km(origin.latitude, origin.longitude, c.latitude, c.longitude), c.name))
    return {
        "allowed": allowed,
        "reason": None if allowed else reason,
        "centres": [{"id": centre.id, "name": centre.name} for centre in centres],
        "default_centre_id": centres[0].id if centres else None,
        "slots": [slot.isoformat() for slot in booking_slots(req.needed_by)],
    }


def _walk_in_donor(db: Session, pledge: Pledge) -> Donor:
    """A donor record for someone without an account. It cannot sign in and is never invited."""
    marker = secrets.token_hex(8)
    user = User(
        email=f"pledge-{pledge.id}-{marker}@pledge.invalid",
        full_name=pledge.name,
        hashed_password=hash_password(secrets.token_urlsafe(24)),
        hospital_id=None,
        is_active=False,
    )
    db.add(user)
    db.flush()
    donor = Donor(user_id=user.id, blood_group=pledge.blood_group, home_pincode="", available=False, consent=True)
    db.add(donor)
    db.flush()
    return donor


def _checked_centre(db: Session, req: Request, slot_at: datetime, centre_id: int) -> Hospital:
    problem = slot_problem(slot_at, req.needed_by)
    if problem:
        raise HTTPException(400, problem)
    centre = db.get(Hospital, centre_id)
    if not centre or not centre.is_blood_centre or centre.status != HospitalStatus.ACTIVE.value:
        raise HTTPException(400, "Choose an active blood centre")
    return centre


def _donor_for(db: Session, pledge: Pledge) -> Donor:
    if pledge.appointment_id is not None:
        previous = db.get(Appointment, pledge.appointment_id)
        alert = db.get(DonorAlert, previous.donor_alert_id) if previous else None
        donor = db.get(Donor, alert.donor_id) if alert else None
        if donor:
            return donor
    return _walk_in_donor(db, pledge)


def _schedule(db: Session, pledge: Pledge, req: Request, slot_at: datetime | None, centre_id: int | None) -> Appointment:
    if slot_at is None:
        raise HTTPException(400, "Choose an appointment time to schedule this pledge")
    allowed, reason = donor_outreach_allowed(req, get_or_create_config(db))
    if not allowed:
        raise HTTPException(400, reason)
    if pledge.blood_group != req.blood_group:
        raise HTTPException(400, f"This request needs {req.blood_group}. The pledge has another blood group")
    centre = _checked_centre(db, req, slot_at, centre_id or req.hospital_id)

    donor = _donor_for(db, pledge)
    alert = DonorAlert(request_id=req.id, donor_id=donor.id, status=DonorAlertStatus.ACCEPTED.value)
    db.add(alert)
    db.flush()
    appointment = Appointment(
        donor_alert_id=alert.id,
        blood_centre_id=centre.id,
        slot_at=as_utc(slot_at),
        status=AppointmentStatus.BOOKED.value,
    )
    db.add(appointment)
    db.flush()
    pledge.appointment_id = appointment.id
    extend_holds_for_donors(db, req)
    if req.status == RequestStatus.DONOR_OUTREACH.value:
        set_request_status(db, req, RequestStatus.AWAITING_DONOR_UNITS.value)
    stop_extra_invites(db, req)
    return appointment


def update_pledge(
    db: Session,
    user: User,
    pledge_id: int,
    *,
    status: str,
    notes: str | None = None,
    slot_at: datetime | None = None,
    blood_centre_id: int | None = None,
) -> Pledge:
    pledge, req = _own_pledge(db, user, pledge_id)
    if pledge.appointment_id is not None:
        previous = db.get(Appointment, pledge.appointment_id)
        if status != PledgeStatus.SCHEDULED.value or not _can_rebook(db, previous):
            raise HTTPException(409, "This pledge already has a donation appointment")
    meta: dict = {"request": req.public_code, "status": status}
    if status == PledgeStatus.SCHEDULED.value:
        appointment = _schedule(db, pledge, req, slot_at, blood_centre_id)
        meta["appointment_id"] = appointment.id
    pledge.status = status
    if notes is not None:
        pledge.notes = notes
    log_action(db, actor_id=user.id, action="pledge.update", entity_type="pledge", entity_id=pledge.id, meta=meta)
    db.commit()
    db.refresh(pledge)
    return pledge


def _booked_appointment(db: Session, pledge: Pledge) -> Appointment:
    if pledge.appointment_id is None:
        raise HTTPException(400, "This pledge has no appointment")
    appointment = db.execute(
        select(Appointment).where(Appointment.id == pledge.appointment_id).with_for_update()
    ).scalar_one()
    if appointment.status != AppointmentStatus.BOOKED.value:
        raise HTTPException(400, f"Appointment is {appointment.status}")
    return appointment


def reschedule_pledge(
    db: Session, user: User, pledge_id: int, *, slot_at: datetime, blood_centre_id: int | None = None
) -> Pledge:
    pledge, req = _own_pledge(db, user, pledge_id)
    appointment = _booked_appointment(db, pledge)
    if not request_is_open(req) or req.remaining_shortage <= 0:
        raise HTTPException(400, "This blood request no longer needs donations")
    centre = _checked_centre(db, req, slot_at, blood_centre_id or appointment.blood_centre_id)
    previous = as_utc(appointment.slot_at)
    appointment.slot_at = as_utc(slot_at)
    appointment.blood_centre_id = centre.id
    log_action(
        db,
        actor_id=user.id,
        action="pledge.reschedule",
        entity_type="pledge",
        entity_id=pledge.id,
        meta={
            "request": req.public_code,
            "appointment_id": appointment.id,
            "from": previous.isoformat(),
            "to": as_utc(slot_at).isoformat(),
            "centre": centre.name,
        },
    )
    db.commit()
    db.refresh(pledge)
    return pledge


def cancel_pledge_appointment(db: Session, user: User, pledge_id: int) -> Pledge:
    pledge, req = _own_pledge(db, user, pledge_id)
    appointment = _booked_appointment(db, pledge)
    appointment.status = AppointmentStatus.CANCELLED.value
    pledge.status = PledgeStatus.DECLINED.value
    db.flush()
    maybe_next_donor_wave(db, req, actor_id=user.id)
    log_action(
        db,
        actor_id=user.id,
        action="pledge.appointment.cancel",
        entity_type="pledge",
        entity_id=pledge.id,
        meta={"request": req.public_code, "appointment_id": appointment.id},
    )
    db.commit()
    db.refresh(pledge)
    return pledge
