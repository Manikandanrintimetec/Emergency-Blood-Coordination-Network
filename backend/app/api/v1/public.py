from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from app.api.serializers import serialize_request
from app.core.deps import require_roles
from app.core.enums import (
    ALLOCATED_RESERVATION_STATUSES,
    BloodGroup,
    Component,
    HospitalStatus,
    Priority,
    RequestStatus,
    RoleName,
)
from app.db.session import get_db
from app.models import Hospital, Request, User
from app.schemas.common import InputModel, ensure_future
from app.services.audit_service import log_action
from app.services.document_service import document_for_request, save_family_document
from app.services.otp_service import request_family_otp, verify_family_otp
from app.services.fulfilment_orchestrator import start_fulfilment
from app.services.request_service import get_request, reserve_own_stock
from app.services.status_service import set_request_status
from app.services.tracking_service import find_by_token, issue_tracking_link, revoke_active_links

router = APIRouter(tags=["public"])


class PublicRequestCreate(InputModel):
    hospital_id: int
    blood_group: BloodGroup
    component: Component
    units_required: int = Field(ge=1, le=50)
    priority: Priority = Priority.NORMAL
    needed_by: datetime
    notes: str | None = Field(default=None, max_length=2000)
    contact_name: str | None = Field(default=None, max_length=128)
    contact_email: str | None = Field(default=None, max_length=255)
    contact_phone: str | None = Field(default=None, max_length=32)

    check_needed_by = field_validator("needed_by")(ensure_future)


class RejectBody(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


class TrackOut(BaseModel):
    status: str
    units_required: int
    units_allocated: int
    last_updated: datetime | None
    public_code: str


@router.get("/public/hospitals")
def public_hospitals(db: Session = Depends(get_db)):
    rows = db.query(Hospital).filter(Hospital.status == HospitalStatus.ACTIVE.value).order_by(Hospital.name).all()
    return [{"id": h.id, "name": h.name, "address": h.address} for h in rows]


@router.post("/public-requests")
def create_public_request(body: PublicRequestCreate, db: Session = Depends(get_db)):
    hospital = (
        db.query(Hospital)
        .filter(Hospital.id == body.hospital_id, Hospital.status == HospitalStatus.ACTIVE.value)
        .first()
    )
    if not hospital:
        raise HTTPException(404, "Hospital not found")
    req = Request(
        public_code=f"PUB-{db.query(Request).count() + 1001}",
        hospital_id=body.hospital_id,
        created_by_id=None,
        blood_group=body.blood_group,
        component=body.component,
        units_required=body.units_required,
        priority=body.priority,
        needed_by=body.needed_by,
        status=RequestStatus.PENDING_VERIFICATION.value,
        remaining_shortage=body.units_required,
        notes=body.notes,
        patient_ref=body.contact_name,
        contact_email=body.contact_email,
        contact_phone=body.contact_phone,
        is_public_submission=True,
        status_changed_at=datetime.now(timezone.utc),
    )
    db.add(req)
    db.flush()
    raw = issue_tracking_link(db, req.id)
    db.commit()
    return {"request_id": req.id, "public_code": req.public_code, "tracking_token": raw, "status": req.status}


@router.post("/public-requests/{request_id}/verify")
def verify_public(
    request_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(RoleName.BLOOD_BANK_OFFICER.value, RoleName.HOSPITAL_ADMIN.value)),
):
    req = db.query(Request).filter(Request.id == request_id).first()
    if not req:
        raise HTTPException(404, "Request not found")
    if req.hospital_id != user.hospital_id:
        raise HTTPException(403, "Not your hospital")
    if req.status != RequestStatus.PENDING_VERIFICATION.value:
        raise HTTPException(400, "Request is not pending verification")
    hospital = db.query(Hospital).filter(Hospital.id == req.hospital_id).first()
    if not hospital or hospital.status != HospitalStatus.ACTIVE.value:
        raise HTTPException(400, "This hospital is not active")
    # A verified family request now follows the same hospital-first path as a staff request.
    set_request_status(db, req, RequestStatus.SEARCHING.value)
    own_reserved = reserve_own_stock(db, req)
    if req.remaining_shortage > 0:
        start_fulfilment(db, req)
    log_action(
        db,
        actor_id=user.id,
        action="public_request.verify",
        entity_type="request",
        entity_id=req.public_code,
        meta={"own_reserved": own_reserved},
    )
    db.commit()
    return serialize_request(get_request(db, req.id), db)


@router.post("/public-requests/{request_id}/reject")
def reject_public(
    request_id: int,
    body: RejectBody,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(RoleName.BLOOD_BANK_OFFICER.value, RoleName.HOSPITAL_ADMIN.value)),
):
    req = db.query(Request).filter(Request.id == request_id).first()
    if not req:
        raise HTTPException(404, "Request not found")
    if req.hospital_id != user.hospital_id:
        raise HTTPException(403, "Not your hospital")
    if req.status != RequestStatus.PENDING_VERIFICATION.value:
        raise HTTPException(400, "Request is not pending verification")
    set_request_status(db, req, RequestStatus.REJECTED.value)
    req.notes = (req.notes or "") + f" | Rejected: {body.reason.strip()}"
    log_action(
        db,
        actor_id=user.id,
        action="public_request.reject",
        entity_type="request",
        entity_id=req.public_code,
        meta={"reason": body.reason.strip()},
    )
    db.commit()
    return {"id": req.id, "status": req.status}


@router.get("/track/{token}", response_model=TrackOut)
def track(token: str, db: Session = Depends(get_db)):
    link = find_by_token(db, token)
    if not link or link.revoked_at is not None:
        raise HTTPException(404, "Tracking link not found")
    exp = link.expires_at if link.expires_at.tzinfo else link.expires_at.replace(tzinfo=timezone.utc)
    if exp < datetime.now(timezone.utc):
        raise HTTPException(410, "Tracking link expired")
    req = get_request(db, link.request_id)
    terminal = {
        RequestStatus.CLOSED.value,
        RequestStatus.CANCELLED.value,
        RequestStatus.EXPIRED.value,
    }
    if req.status in terminal:
        changed = req.status_changed_at or req.created_at
        if changed.tzinfo is None:
            changed = changed.replace(tzinfo=timezone.utc)
        if changed + timedelta(hours=24) < datetime.now(timezone.utc):
            raise HTTPException(410, "Tracking link expired")
    return _track_payload(req)


def _track_payload(req: Request) -> TrackOut:
    allocated = sum(
        1
        for reservation in req.reservations
        if reservation.status in ALLOCATED_RESERVATION_STATUSES
    )
    return TrackOut(
        status=req.status,
        units_required=req.units_required,
        units_allocated=allocated,
        last_updated=req.status_changed_at or req.created_at,
        public_code=req.public_code,
    )


@router.get("/public-requests/pending")
def pending_public(
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(RoleName.BLOOD_BANK_OFFICER.value, RoleName.HOSPITAL_ADMIN.value)),
):
    if not user.hospital_id:
        return []
    rows = (
        db.query(Request)
        .filter(
            Request.hospital_id == user.hospital_id,
            Request.status == RequestStatus.PENDING_VERIFICATION.value,
            Request.is_public_submission.is_(True),
        )
        .order_by(Request.created_at.desc())
        .all()
    )
    return [
        {
            "id": r.id,
            "public_code": r.public_code,
            "blood_group": r.blood_group,
            "component": r.component,
            "units_required": r.units_required,
            "priority": r.priority,
            "needed_by": r.needed_by,
            "notes": r.notes,
            "patient_ref": r.patient_ref,
            "document_name": (document_for_request(db, r.id).original_name if document_for_request(db, r.id) else None),
        }
        for r in rows
    ]


@router.post("/public-requests/{request_id}/document")
def upload_document(
    request_id: int,
    tracking_token: str = Form(...),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    document = save_family_document(db, request_id, tracking_token, file)
    return {"document_name": document.original_name, "size_bytes": document.size_bytes}


class FamilyOtpRequest(BaseModel):
    public_code: str = Field(min_length=3, max_length=32)
    email: str = Field(min_length=3, max_length=255)


class FamilyOtpVerify(FamilyOtpRequest):
    code: str = Field(min_length=6, max_length=6)


@router.post("/track/otp/request")
def family_otp_request(body: FamilyOtpRequest, db: Session = Depends(get_db)):
    return request_family_otp(db, body.public_code, body.email)


@router.post("/track/otp/verify", response_model=TrackOut)
def family_otp_verify(body: FamilyOtpVerify, db: Session = Depends(get_db)):
    req = verify_family_otp(db, body.public_code, body.email, body.code)
    return _track_payload(get_request(db, req.id))


@router.post("/track/{token}/revoke")
def revoke_track(
    token: str,
    db: Session = Depends(get_db),
    user: User = Depends(
        require_roles(
            RoleName.BLOOD_BANK_OFFICER.value,
            RoleName.HOSPITAL_ADMIN.value,
            RoleName.PLATFORM_ADMIN.value,
        )
    ),
):
    link = find_by_token(db, token)
    if not link:
        raise HTTPException(404, "Tracking link not found")
    req = get_request(db, link.request_id)
    if user.hospital_id and req.hospital_id != user.hospital_id:
        if RoleName.PLATFORM_ADMIN.value not in {r.role for r in user.roles}:
            raise HTTPException(403, "Not authorised")
    revoke_active_links(db, req.id)
    raw = issue_tracking_link(db, req.id)
    log_action(db, actor_id=user.id, action="tracking.revoke_regenerate", entity_type="request", entity_id=req.public_code)
    db.commit()
    return {"revoked": True, "new_tracking_token": raw}
