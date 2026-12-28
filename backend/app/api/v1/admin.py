from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.deps import require_roles
from app.core.enums import RoleName
from app.core.security import hash_password
from app.db.session import get_db
from app.models import Hospital, User, UserRole
from app.schemas.admin import (
    HospitalCreate,
    HospitalOut,
    HospitalProfileUpdate,
    HospitalStatusUpdate,
    NetworkConfigOut,
    NetworkConfigUpdate,
    StaffCreate,
)
from app.services.audit_service import log_action
from app.services.config_service import get_or_create_config

router = APIRouter(tags=["admin"])


@router.get("/admin/hospitals", response_model=list[HospitalOut])
def list_hospitals(
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(RoleName.PLATFORM_ADMIN.value)),
):
    return db.query(Hospital).order_by(Hospital.name).all()


@router.post("/admin/hospitals", response_model=HospitalOut)
def create_hospital(
    body: HospitalCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(RoleName.PLATFORM_ADMIN.value)),
):
    if db.query(Hospital).filter(Hospital.name == body.name).first():
        raise HTTPException(400, "Hospital name already exists")
    h = Hospital(
        name=body.name,
        licence_number=body.licence_number,
        address=body.address,
        latitude=body.latitude,
        longitude=body.longitude,
        is_blood_centre=body.is_blood_centre,
        status="pending",
        stock_confirmed_at=None,
    )
    db.add(h)
    log_action(db, actor_id=user.id, action="hospital.create", entity_type="hospital", entity_id=body.name)
    db.commit()
    db.refresh(h)
    return h


@router.patch("/admin/hospitals/{hospital_id}/status", response_model=HospitalOut)
def update_status(
    hospital_id: int,
    body: HospitalStatusUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(RoleName.PLATFORM_ADMIN.value)),
):
    h = db.query(Hospital).filter(Hospital.id == hospital_id).first()
    if not h:
        raise HTTPException(404, "Hospital not found")
    h.status = body.status
    db.commit()
    db.refresh(h)
    return h


@router.patch("/hospitals/me", response_model=HospitalOut)
def update_my_hospital(
    body: HospitalProfileUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(RoleName.HOSPITAL_ADMIN.value)),
):
    if not user.hospital_id:
        raise HTTPException(400, "No hospital on account")
    hospital = db.query(Hospital).filter(Hospital.id == user.hospital_id).first()
    if not hospital:
        raise HTTPException(404, "Hospital not found")
    if body.address is not None:
        hospital.address = body.address
    if body.latitude is not None:
        hospital.latitude = round(body.latitude, 2)
    if body.longitude is not None:
        hospital.longitude = round(body.longitude, 2)
    if body.is_blood_centre is not None:
        hospital.is_blood_centre = body.is_blood_centre
    log_action(db, actor_id=user.id, action="hospital.profile", entity_type="hospital", entity_id=hospital.id)
    db.commit()
    db.refresh(hospital)
    return hospital


@router.get("/admin/summary")
def network_summary(
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(RoleName.PLATFORM_ADMIN.value)),
):
    from datetime import date, timedelta

    from app.core.enums import RequestStatus, UnitStatus
    from app.models import BloodUnit, Request

    open_statuses = {
        RequestStatus.PENDING_VERIFICATION.value,
        RequestStatus.SEARCHING.value,
        RequestStatus.PARTIALLY_FULFILLED.value,
        RequestStatus.DONOR_OUTREACH.value,
        RequestStatus.AWAITING_DONOR_UNITS.value,
        RequestStatus.FULLY_ALLOCATED.value,
        RequestStatus.AWAITING_CLINICAL_RELEASE.value,
        RequestStatus.DISPATCHED.value,
    }
    soon = date.today() + timedelta(days=7)
    return {
        "hospitals_active": db.query(Hospital).filter(Hospital.status == "active").count(),
        "hospitals_pending": db.query(Hospital).filter(Hospital.status == "pending").count(),
        "open_requests": db.query(Request).filter(Request.status.in_(open_statuses)).count(),
        "units_available": db.query(BloodUnit).filter(BloodUnit.status == UnitStatus.AVAILABLE.value).count(),
        "units_expiring_7d": db.query(BloodUnit)
        .filter(BloodUnit.status == UnitStatus.AVAILABLE.value, BloodUnit.expires_at <= soon)
        .count(),
    }


@router.post("/hospitals/me/staff")
def add_staff(
    body: StaffCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(RoleName.HOSPITAL_ADMIN.value, RoleName.PLATFORM_ADMIN.value)),
):
    if not user.hospital_id and RoleName.PLATFORM_ADMIN.value not in {r.role for r in user.roles}:
        raise HTTPException(400, "No hospital on account")
    if db.query(User).filter(User.email == body.email.lower()).first():
        raise HTTPException(400, "Email already registered")
    staff = User(
        email=body.email.lower(),
        full_name=body.full_name,
        hashed_password=hash_password(body.password),
        hospital_id=user.hospital_id,
    )
    db.add(staff)
    db.flush()
    for role in body.roles:
        db.add(UserRole(user_id=staff.id, role=role))
    db.commit()
    return {"id": staff.id, "email": staff.email, "roles": body.roles}


@router.get("/admin/config", response_model=NetworkConfigOut)
def get_config(
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(RoleName.PLATFORM_ADMIN.value)),
):
    return get_or_create_config(db)


@router.put("/admin/config", response_model=NetworkConfigOut)
def put_config(
    body: NetworkConfigUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(RoleName.PLATFORM_ADMIN.value)),
):
    cfg = get_or_create_config(db)
    data = body.model_dump(exclude_unset=True)
    if "radius_ladder_km" in data and data["radius_ladder_km"] is not None:
        cfg.radius_ladder_km = ",".join(str(x) for x in data.pop("radius_ladder_km"))
    for k, v in data.items():
        setattr(cfg, k, v)
    db.commit()
    db.refresh(cfg)
    return cfg
