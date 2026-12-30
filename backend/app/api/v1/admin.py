from datetime import datetime, timezone

import httpx
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.deps import require_roles
from app.core.enums import HospitalStatus, RoleName
from app.db.session import get_db
from app.models import Hospital, User
from app.schemas.admin import (
    HospitalCreate,
    HospitalOut,
    HospitalProfileUpdate,
    HospitalStatusUpdate,
    LicenceVerifyRequest,
    NetworkConfigOut,
    NetworkConfigUpdate,
    StaffCreate,
    StaffOut,
    StaffUpdate,
    TrackingLinkReplace,
)
from app.schemas.auth import PasswordReset
from app.services import admin_service
from app.services.audit_service import log_action
from app.services.config_service import get_or_create_config
from app.services.metrics_service import success_measures as build_measures
from app.services.tracking_service import replace_link_for_code

router = APIRouter(tags=["admin"])


def _staff_out(staff: User) -> StaffOut:
    return StaffOut(
        id=staff.id,
        email=staff.email,
        full_name=staff.full_name,
        hospital_id=staff.hospital_id,
        roles=admin_service.role_names(staff),
        is_active=staff.is_active,
    )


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
        latitude=round(body.latitude, 2),
        longitude=round(body.longitude, 2),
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
    return admin_service.change_hospital_status(db, user, hospital_id, body.status)


@router.post("/admin/hospitals/{hospital_id}/verify-licence", response_model=HospitalOut)
def verify_hospital_licence(
    hospital_id: int,
    body: LicenceVerifyRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(RoleName.PLATFORM_ADMIN.value)),
):
    hospital = db.get(Hospital, hospital_id)
    if not hospital:
        raise HTTPException(404, "Hospital not found")
    verified = body.verified
    notes = body.notes
    settings = get_settings()
    if body.auto_check:
        if not settings.licence_registry_url:
            raise HTTPException(400, "External licence registry URL is not configured")
        headers = (
            {"Authorization": f"Bearer {settings.licence_registry_api_key}"}
            if settings.licence_registry_api_key
            else {}
        )
        try:
            resp = httpx.get(
                settings.licence_registry_url,
                params={"licence_number": hospital.licence_number},
                headers=headers,
                timeout=5.0,
            )
            resp.raise_for_status()
            data = resp.json()
            verified = bool(data.get("verified"))
            notes = notes or data.get("notes") or "Verified via external licence registry"
        except (httpx.HTTPError, ValueError) as exc:
            raise HTTPException(502, f"External licence registry check failed: {type(exc).__name__}") from exc
    if verified is None:
        raise HTTPException(400, "Provide verified=true/false or auto_check=true")
    hospital.licence_verified = verified
    hospital.licence_verified_at = datetime.now(timezone.utc) if verified else None
    hospital.licence_notes = notes
    log_action(
        db,
        actor_id=user.id,
        action="hospital.licence.verify",
        entity_type="hospital",
        entity_id=hospital.id,
        meta={
            "verified": verified,
            "licence_number": hospital.licence_number,
            "notes": notes,
            "auto_check": body.auto_check,
        },
        hospital_id=hospital.id,
    )
    db.commit()
    db.refresh(hospital)
    return hospital


@router.get("/admin/hospitals/{hospital_id}/staff", response_model=list[StaffOut])
def list_hospital_staff(
    hospital_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(RoleName.PLATFORM_ADMIN.value)),
):
    return [_staff_out(staff) for staff in admin_service.list_staff(db, hospital_id)]


@router.post("/admin/hospitals/{hospital_id}/staff", response_model=StaffOut)
def add_hospital_staff(
    hospital_id: int,
    body: StaffCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(RoleName.PLATFORM_ADMIN.value)),
):
    return _staff_out(admin_service.create_hospital_staff(db, user, hospital_id, **body.model_dump()))


@router.patch("/admin/hospitals/{hospital_id}/staff/{staff_id}", response_model=StaffOut)
def update_hospital_staff(
    hospital_id: int,
    staff_id: int,
    body: StaffUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(RoleName.PLATFORM_ADMIN.value)),
):
    return _staff_out(admin_service.update_staff(db, user, hospital_id, staff_id, **body.model_dump()))


@router.post("/admin/hospitals/{hospital_id}/staff/{staff_id}/reset-password", response_model=StaffOut)
def reset_hospital_staff_password(
    hospital_id: int,
    staff_id: int,
    body: PasswordReset,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(RoleName.PLATFORM_ADMIN.value)),
):
    return _staff_out(admin_service.reset_staff_password(db, user, hospital_id, staff_id, body.new_password))


@router.get("/hospitals/me", response_model=HospitalOut)
def get_my_hospital(
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(RoleName.HOSPITAL_ADMIN.value)),
):
    return admin_service.get_hospital(db, user.hospital_id)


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


@router.get("/admin/metrics")
def success_measures(
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(RoleName.PLATFORM_ADMIN.value)),
):
    return build_measures(db)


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
        RequestStatus.AWAITING_CLINICAL_RELEASE.value,
        RequestStatus.RELEASED_FOR_DISPATCH.value,
        RequestStatus.DISPATCHED.value,
        RequestStatus.RECEIVED.value,
    }
    soon = date.today() + timedelta(days=7)
    return {
        "hospitals_active": db.query(Hospital).filter(Hospital.status == HospitalStatus.ACTIVE.value).count(),
        "hospitals_pending": db.query(Hospital).filter(Hospital.status == HospitalStatus.PENDING.value).count(),
        "open_requests": db.query(Request).filter(Request.status.in_(open_statuses)).count(),
        "units_available": db.query(BloodUnit).filter(BloodUnit.status == UnitStatus.AVAILABLE.value).count(),
        "units_expiring_7d": db.query(BloodUnit)
        .filter(BloodUnit.status == UnitStatus.AVAILABLE.value, BloodUnit.expires_at <= soon)
        .count(),
    }


@router.get("/hospitals/me/staff", response_model=list[StaffOut])
def list_my_staff(
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(RoleName.HOSPITAL_ADMIN.value)),
):
    return [_staff_out(staff) for staff in admin_service.list_staff(db, user.hospital_id)]


@router.post("/hospitals/me/staff", response_model=StaffOut)
def add_staff(
    body: StaffCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(RoleName.HOSPITAL_ADMIN.value, RoleName.PLATFORM_ADMIN.value)),
):
    return _staff_out(admin_service.create_own_staff(db, user, **body.model_dump()))


@router.patch("/hospitals/me/staff/{staff_id}", response_model=StaffOut)
def update_my_staff(
    staff_id: int,
    body: StaffUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(RoleName.HOSPITAL_ADMIN.value)),
):
    return _staff_out(admin_service.update_staff(db, user, user.hospital_id, staff_id, **body.model_dump()))


@router.post("/hospitals/me/staff/{staff_id}/reset-password", response_model=StaffOut)
def reset_my_staff_password(
    staff_id: int,
    body: PasswordReset,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(RoleName.HOSPITAL_ADMIN.value)),
):
    return _staff_out(admin_service.reset_staff_password(db, user, user.hospital_id, staff_id, body.new_password))


@router.post("/admin/tracking-links/replace")
def replace_tracking_link(
    body: TrackingLinkReplace,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(RoleName.PLATFORM_ADMIN.value)),
):
    return replace_link_for_code(db, user, body.public_code)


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
    return admin_service.update_network_config(db, user, body.model_dump(exclude_unset=True))
