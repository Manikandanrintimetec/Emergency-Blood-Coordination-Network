from datetime import date, datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session, joinedload

from app.core.deps import get_current_user, require_roles
from app.core.enums import BloodGroup, RoleName
from app.core.security import validate_password_strength
from app.db.session import get_db
from app.models import Appointment, DonorAlert, Hospital, User
from app.schemas.common import InputModel
from app.services import donor_outreach_service, donor_service

router = APIRouter(tags=["donors"])


class DonorRegister(InputModel):
    email: str
    full_name: str
    password: str
    blood_group: BloodGroup
    home_pincode: str
    age: int = Field(ge=18, le=65)
    weight_kg: float = Field(ge=50)
    consent: bool
    last_donation_date: date | None = None

    @field_validator("password")
    @classmethod
    def password_is_strong(cls, value: str) -> str:
        return validate_password_strength(value)


class DonorProfileUpdate(InputModel):
    blood_group: BloodGroup | None = None
    home_pincode: str | None = None
    age: int | None = Field(default=None, ge=18, le=65)
    weight_kg: float | None = Field(default=None, ge=50)
    last_donation_date: date | None = None
    available: bool | None = None


class AcceptInvite(BaseModel):
    blood_centre_id: int
    slot_at: datetime


@router.post("/donors/register")
def register(body: DonorRegister, db: Session = Depends(get_db)):
    donor = donor_service.register_donor(
        db,
        email=body.email,
        full_name=body.full_name,
        password=body.password,
        blood_group=body.blood_group,
        home_pincode=body.home_pincode,
        age=body.age,
        weight_kg=body.weight_kg,
        consent=body.consent,
        last_donation_date=body.last_donation_date,
    )
    return {"donor_id": donor.id, "user_id": donor.user_id, "blood_group": donor.blood_group}


@router.get("/donors/me")
def get_me(db: Session = Depends(get_db), user: User = Depends(require_roles(RoleName.DONOR.value))):
    donor = donor_service.get_donor_for_user(db, user.id)
    return {
        "blood_group": donor.blood_group,
        "home_pincode": donor.home_pincode,
        "age": donor.age,
        "weight_kg": donor.weight_kg,
        "last_donation_date": donor.last_donation_date,
        "available": donor.available,
        "consent": donor.consent,
    }


@router.put("/donors/me")
def update_me(
    body: DonorProfileUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(RoleName.DONOR.value)),
):
    donor = donor_service.update_donor_profile(
        db,
        user,
        blood_group=body.blood_group,
        home_pincode=body.home_pincode,
        age=body.age,
        weight_kg=body.weight_kg,
        last_donation_date=body.last_donation_date,
        available=body.available,
    )
    return {
        "blood_group": donor.blood_group,
        "home_pincode": donor.home_pincode,
        "age": donor.age,
        "weight_kg": donor.weight_kg,
        "last_donation_date": donor.last_donation_date,
        "available": donor.available,
        "consent": donor.consent,
    }


@router.get("/donors/me/eligibility")
def eligibility(db: Session = Depends(get_db), user: User = Depends(require_roles(RoleName.DONOR.value))):
    donor = donor_service.get_donor_for_user(db, user.id)
    return donor_service.eligibility_precheck(donor)


@router.get("/donors/me/donations")
def my_donations(db: Session = Depends(get_db), user: User = Depends(require_roles(RoleName.DONOR.value))):
    donor = donor_service.get_donor_for_user(db, user.id)
    rows = donor_service.donation_history(db, donor.id)
    return [{"id": d.id, "hospital_id": d.hospital_id, "collected_at": d.collected_at} for d in rows]


@router.get("/donors/me/alerts")
def my_alerts(db: Session = Depends(get_db), user: User = Depends(require_roles(RoleName.DONOR.value))):
    donor = donor_service.get_donor_for_user(db, user.id)
    alerts = db.query(DonorAlert).filter(DonorAlert.donor_id == donor.id).order_by(DonorAlert.created_at.desc()).all()
    rows = []
    for alert in alerts:
        appointment = db.query(Appointment).filter(Appointment.donor_alert_id == alert.id).first()
        rows.append(
            {
                "id": alert.id,
                "request_id": alert.request_id,
                "status": alert.status,
                "created_at": alert.created_at,
                "appointment_id": appointment.id if appointment else None,
                "appointment_status": appointment.status if appointment else None,
            }
        )
    return rows


@router.post("/donor-alerts/{alert_id}/accept")
def accept_alert(
    alert_id: int,
    body: AcceptInvite,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(RoleName.DONOR.value)),
):
    return donor_outreach_service.accept_donor_alert(
        db, user, alert_id, body.blood_centre_id, body.slot_at
    )


@router.post("/donor-appointments/{appointment_id}/cancel")
def cancel_appointment(
    appointment_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(RoleName.DONOR.value)),
):
    appointment = donor_outreach_service.cancel_donor_appointment(db, user, appointment_id)
    return {"id": appointment.id, "status": appointment.status}


@router.post("/donor-alerts/{alert_id}/decline")
def decline_alert(
    alert_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(RoleName.DONOR.value)),
):
    alert = donor_outreach_service.decline_donor_alert(db, user, alert_id)
    return {"id": alert.id, "status": alert.status}


@router.get("/blood-centres/{centre_id}/slots")
def slots(centre_id: int, db: Session = Depends(get_db)):
    centre = db.query(Hospital).filter(Hospital.id == centre_id, Hospital.is_blood_centre.is_(True)).first()
    if not centre:
        return []
    # Demo slots: next 3 mornings
    from datetime import timedelta, timezone

    now = datetime.now(timezone.utc)
    return [
        {"slot_at": (now + timedelta(days=i + 1)).replace(hour=9, minute=0, second=0, microsecond=0).isoformat()}
        for i in range(3)
    ]


@router.post("/requests/{request_id}/donor-outreach")
def start_outreach(
    request_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(RoleName.BLOOD_BANK_OFFICER.value, RoleName.HOSPITAL_ADMIN.value)),
):
    from app.services.request_service import get_request

    from app.services.fulfilment_orchestrator import hospital_search_exhausted

    req = get_request(db, request_id)
    if req.hospital_id != user.hospital_id:
        from fastapi import HTTPException

        raise HTTPException(403, "Not your hospital request")
    if not hospital_search_exhausted(db, req):
        from fastapi import HTTPException

        raise HTTPException(400, "Hospital search is still running")
    alerts = donor_outreach_service.start_donor_outreach(db, req, actor_id=user.id)
    db.commit()
    return {"invited": len(alerts), "status": req.status, "alert_ids": [a.id for a in alerts]}
