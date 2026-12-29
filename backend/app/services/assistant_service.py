"""Facts the assistant explains. Counts only; no patient or contact data."""

from __future__ import annotations

import re
from collections import Counter
from datetime import datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.ai import ai_service
from app.ai.base import staff_zone
from app.ai.stub_adapter import StubAIAdapter
from app.core.enums import AppointmentStatus, DonorAlertStatus, OfferStatus, RoleName, UnitStatus
from app.models import Appointment, BloodUnit, Donation, DonorAlert, Hospital, Offer, Request, User
from app.rules.donor_rules import OPEN_REQUEST_STATUSES, as_utc
from app.services.request_service import get_request

_local_rules = StubAIAdapter()


def _booking_day(slot_at: datetime, utc_offset_minutes: int | None) -> str:
    zone = staff_zone(utc_offset_minutes)
    local = as_utc(slot_at).astimezone(zone)
    if local - datetime.now(zone) < timedelta(days=7):
        return local.strftime("%A")
    return local.strftime("%d %b")


def shortage_facts(db: Session, req: Request, utc_offset_minutes: int | None = None) -> dict:
    appointments = db.query(Appointment).join(DonorAlert, Appointment.donor_alert_id == DonorAlert.id)
    booked = (
        appointments.with_entities(Appointment.slot_at)
        .filter(
            DonorAlert.request_id == req.id,
            Appointment.status.in_([AppointmentStatus.BOOKED.value, AppointmentStatus.CHECKED_IN.value]),
        )
        .order_by(Appointment.slot_at)
        .all()
    )
    days = Counter(_booking_day(slot_at, utc_offset_minutes) for (slot_at,) in booked)
    invited = (
        db.query(DonorAlert)
        .filter(DonorAlert.request_id == req.id, DonorAlert.status == DonorAlertStatus.INVITED.value)
        .count()
    )
    testing = (
        db.query(BloodUnit)
        .join(Donation, BloodUnit.donation_id == Donation.id)
        .join(Appointment, Donation.appointment_id == Appointment.id)
        .join(DonorAlert, Appointment.donor_alert_id == DonorAlert.id)
        .filter(DonorAlert.request_id == req.id, BloodUnit.status == UnitStatus.QUARANTINED.value)
        .count()
    )
    return {
        "units_required": req.units_required,
        "remaining_shortage": req.remaining_shortage,
        "current_radius_km": req.current_radius_km,
        "status": req.status,
        "donor_bookings": [{"day": day, "count": count} for day, count in days.items()],
        "donors_invited": invited,
        "donor_units_in_testing": testing,
    }


def insight_stats(db: Session) -> dict:
    expired_offers = (
        db.query(Hospital.name, func.count(Offer.id))
        .join(Offer, Offer.hospital_id == Hospital.id)
        .filter(Offer.status == OfferStatus.EXPIRED.value)
        .group_by(Hospital.name)
        .order_by(func.count(Offer.id).desc())
        .limit(5)
        .all()
    )
    shortage = (
        db.query(Request.blood_group, func.sum(Request.remaining_shortage), func.count(Request.id))
        .filter(Request.remaining_shortage > 0, Request.status.in_(list(OPEN_REQUEST_STATUSES)))
        .group_by(Request.blood_group)
        .order_by(func.count(Request.id).desc(), func.sum(Request.remaining_shortage).desc())
        .all()
    )
    expired_unused = db.query(BloodUnit).filter(BloodUnit.status == UnitStatus.EXPIRED.value).count()
    return {
        "slowest_hospitals": [{"name": name, "expired_offers": count} for name, count in expired_offers],
        "short_groups": [
            {"blood_group": group, "shortage": int(total), "requests": count} for group, total, count in shortage
        ],
        "expired_unused": expired_unused,
    }


def summarize_request(db: Session, user: User, request_id: int, utc_offset_minutes: int | None = None) -> str:
    req = get_request(db, request_id)
    if req.hospital_id != user.hospital_id:
        raise HTTPException(403, "Not your hospital request")
    return ai_service.summarize_shortage(shortage_facts(db, req, utc_offset_minutes))


def _can_summarize(user: User, hospital_id: int) -> bool:
    if RoleName.PLATFORM_ADMIN.value in {role.role for role in user.roles}:
        return True
    return user.hospital_id == hospital_id


def _latest_request(db: Session, user: User) -> Request | None:
    if not user.hospital_id:
        return None
    return (
        db.query(Request).filter(Request.hospital_id == user.hospital_id).order_by(Request.created_at.desc()).first()
    )


def _chat_context(db: Session, req: Request | None, utc_offset_minutes: int | None) -> str:
    lines = ["Use these facts when they help. Do not invent counts."]
    if req:
        facts = _local_rules.summarize_shortage(shortage_facts(db, req, utc_offset_minutes))
        lines.append(f"Request {req.public_code} ({req.priority}): {facts}")
    lines.append(_local_rules.operational_insights(insight_stats(db)))
    return "\n".join(lines)


def chat(db: Session, user: User, message: str, utc_offset_minutes: int | None = None) -> dict:
    code = re.search(r"\b(?:REQ|PUB)-\d+\b", message, re.I)
    if code:
        req = db.query(Request).filter(Request.public_code == code.group(0).upper()).first()
        if req and not _can_summarize(user, req.hospital_id):
            raise HTTPException(403, "Not your hospital request")
    else:
        req = _latest_request(db, user)
    context = _chat_context(db, req, utc_offset_minutes)
    result = ai_service.interpret(message, context=context, utc_offset_minutes=utc_offset_minutes)
    if result["intent"] == "insights" and not result.get("reply"):
        result["reply"] = ai_service.operational_insights(insight_stats(db))
    elif result["intent"] == "summary" and not result.get("reply"):
        if not req:
            result["reply"] = "I could not find a request to summarize."
        else:
            summary = ai_service.summarize_shortage(shortage_facts(db, req, utc_offset_minutes))
            result["reply"] = f"{req.public_code}: {summary}"
    result["requires_staff_confirm"] = result.get("intent") == "draft"
    result.setdefault("provider", "local")
    return result
