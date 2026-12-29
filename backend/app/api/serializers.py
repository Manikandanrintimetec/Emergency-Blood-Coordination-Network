"""Shapes database rows into API responses. Shared by routers so none of them imports another router."""

from sqlalchemy.orm import Session

from app.core.enums import (
    ALLOCATED_RESERVATION_STATUSES,
    AppointmentStatus,
    DonorAlertStatus,
    ReservationStatus,
    UnitStatus,
)
from app.schemas.requests import OfferOut, RequestOut, ReservationOut
from app.models import Appointment, BloodUnit, Donation, DonorAlert, EmergencyRelease, Offer, Request, RequestDocument, Reservation
from app.services.tracking_service import active_tracking_link

LIVE_RESERVATION_STATUSES = set(ALLOCATED_RESERVATION_STATUSES)


def _document_name(db: Session, request_id: int) -> str | None:
    row = (
        db.query(RequestDocument)
        .filter(RequestDocument.request_id == request_id)
        .order_by(RequestDocument.id.desc())
        .first()
    )
    return row.original_name if row else None


def _emergency_reason(db: Session, request_id: int) -> str | None:
    row = db.query(EmergencyRelease).filter(EmergencyRelease.request_id == request_id).first()
    return row.reason if row else None


def _reservation_unit_status(reservation: Reservation) -> str | None:
    if reservation.status == ReservationStatus.RETURNED.value:
        return UnitStatus.RETURNED.value
    return reservation.unit.status if reservation.unit else None


def offer_to_out(offer: Offer) -> OfferOut:
    return OfferOut(
        id=offer.id,
        request_id=offer.request_id,
        hospital_id=offer.hospital_id,
        hospital_name=offer.hospital.name if offer.hospital else None,
        wave=offer.wave,
        radius_km=offer.radius_km,
        units_requested=offer.units_requested,
        units_accepted=offer.units_accepted,
        status=offer.status,
        reject_reason=offer.reject_reason,
        expires_at=offer.expires_at,
    )


def _count_units_in_testing(db: Session, request_id: int) -> int:
    return (
        db.query(BloodUnit)
        .join(Donation, BloodUnit.donation_id == Donation.id)
        .join(Appointment, Donation.appointment_id == Appointment.id)
        .join(DonorAlert, Appointment.donor_alert_id == DonorAlert.id)
        .filter(DonorAlert.request_id == request_id, BloodUnit.status == UnitStatus.QUARANTINED.value)
        .count()
    )


def _donor_progress(db: Session, request_id: int) -> tuple[int, int]:
    invited = (
        db.query(DonorAlert)
        .filter(DonorAlert.request_id == request_id, DonorAlert.status == DonorAlertStatus.INVITED.value)
        .count()
    )
    booked = (
        db.query(Appointment)
        .join(DonorAlert, Appointment.donor_alert_id == DonorAlert.id)
        .filter(
            DonorAlert.request_id == request_id,
            Appointment.status.in_([AppointmentStatus.BOOKED.value, AppointmentStatus.CHECKED_IN.value]),
        )
        .count()
    )
    return invited, booked


def serialize_request(req: Request, db: Session | None = None) -> RequestOut:
    hospital_reserved = 0
    donor_reserved = 0
    for reservation in req.reservations:
        if reservation.status not in LIVE_RESERVATION_STATUSES:
            continue
        if reservation.unit and reservation.unit.donation_id:
            donor_reserved += 1
        else:
            hospital_reserved += 1
    live_allocated = hospital_reserved + donor_reserved
    invited, booked = _donor_progress(db, req.id) if db is not None else (0, 0)
    return RequestOut(
        id=req.id,
        public_code=req.public_code,
        hospital_id=req.hospital_id,
        hospital_name=req.hospital.name if req.hospital else None,
        blood_group=req.blood_group,
        component=req.component,
        units_required=req.units_required,
        priority=req.priority,
        needed_by=req.needed_by,
        status=req.status,
        current_radius_km=req.current_radius_km,
        current_wave=req.current_wave,
        remaining_shortage=max(0, req.units_required - live_allocated),
        hospital_reserved=hospital_reserved,
        donor_units_reserved=donor_reserved,
        donor_units_in_testing=_count_units_in_testing(db, req.id) if db is not None else 0,
        donors_invited=invited,
        donors_booked=booked,
        notes=req.notes,
        tracking_link_active=bool(db and active_tracking_link(db, req.id)),
        family_calls=req.family_calls or 0,
        allow_compatible_substitution=bool(req.allow_compatible_substitution),
        document_name=_document_name(db, req.id) if db is not None else None,
        emergency_reason=_emergency_reason(db, req.id) if db is not None else None,
        offers=[offer_to_out(o) for o in req.offers],
        reservations=[
            ReservationOut(
                id=r.id,
                unit_id=r.unit_id,
                unit_code=r.unit.unit_code if r.unit else None,
                hospital_id=r.hospital_id,
                hospital_name=r.hospital.name if r.hospital else None,
                status=r.status,
                unit_status=_reservation_unit_status(r),
                hold_expires_at=r.hold_expires_at,
            )
            for r in req.reservations
        ],
    )
