from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.api.serializers import serialize_request
from app.core.deps import require_roles
from app.core.enums import RoleName
from app.db.session import get_db
from app.models import User
from app.schemas.requests import EmergencyProtocolCreate, RequestCreate, RequestOut, ReservationCreate
from app.services import release_transfer_service, request_service
from app.services.audit_service import log_action
from app.services.metrics_service import record_family_call
from app.services.document_service import open_document
from app.services.emergency_service import record_emergency_protocol
from app.services.substitution_service import enable_substitution
from app.services.tracking_service import active_tracking_link, issue_tracking_link, revoke_active_links

router = APIRouter(prefix="/requests", tags=["requests"])


@router.post("", response_model=RequestOut)
def create_request(
    body: RequestCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(RoleName.BLOOD_BANK_OFFICER.value, RoleName.HOSPITAL_ADMIN.value)),
):
    req = request_service.create_request(
        db,
        user,
        blood_group=body.blood_group,
        component=body.component,
        units_required=body.units_required,
        priority=body.priority,
        needed_by=body.needed_by,
        notes=body.notes,
        patient_ref=body.patient_ref,
    )
    return serialize_request(req, db)


@router.get("", response_model=list[RequestOut])
def list_requests(
    db: Session = Depends(get_db),
    user: User = Depends(
        require_roles(
            RoleName.BLOOD_BANK_OFFICER.value,
            RoleName.MEDICAL_OFFICER.value,
            RoleName.HOSPITAL_ADMIN.value,
        )
    ),
):
    if not user.hospital_id:
        return []
    rows = request_service.list_requests_for_hospital(db, user.hospital_id)
    return [serialize_request(request_service.get_request(db, r.id), db) for r in rows]


@router.get("/{request_id}", response_model=RequestOut)
def get_request(
    request_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(
        require_roles(
            RoleName.BLOOD_BANK_OFFICER.value,
            RoleName.MEDICAL_OFFICER.value,
            RoleName.HOSPITAL_ADMIN.value,
            RoleName.PLATFORM_ADMIN.value,
        )
    ),
):
    req = request_service.get_request(db, request_id)
    if not _can_access_request(user, req.hospital_id):
        raise HTTPException(403, "Not your hospital request")
    out = serialize_request(req, db)
    if user.hospital_id != req.hospital_id:
        out.notes = None
    return out


@router.post("/{request_id}/clinical-release/approve")
def clinical_release(
    request_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(RoleName.MEDICAL_OFFICER.value)),
):
    return release_transfer_service.approve_clinical_release(db, user, request_id)


@router.post("/{request_id}/reservations")
def reserve_cleared_unit(
    request_id: int,
    body: ReservationCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(RoleName.MEDICAL_OFFICER.value)),
):
    from app.services.donation_testing_service import reserve_available_unit

    return reserve_available_unit(db, user, request_id, body.unit_code)


@router.post("/{request_id}/reservations/{reservation_id}/cancel", response_model=RequestOut)
def cancel_reservation(
    request_id: int,
    reservation_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(RoleName.BLOOD_BANK_OFFICER.value, RoleName.HOSPITAL_ADMIN.value)),
):
    return serialize_request(request_service.cancel_reservation(db, user, request_id, reservation_id), db)


@router.post("/{request_id}/cancel")
def cancel_request(
    request_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(RoleName.BLOOD_BANK_OFFICER.value, RoleName.HOSPITAL_ADMIN.value)),
):
    return serialize_request(request_service.cancel_request(db, user, request_id), db)


def _can_access_request(user: User, hospital_id: int) -> bool:
    roles = {role.role for role in user.roles}
    if RoleName.PLATFORM_ADMIN.value in roles:
        return True
    return user.hospital_id == hospital_id


@router.post("/{request_id}/family-calls", response_model=RequestOut)
def log_family_call(
    request_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(RoleName.BLOOD_BANK_OFFICER.value, RoleName.HOSPITAL_ADMIN.value)),
):
    return serialize_request(record_family_call(db, user, request_id), db)


@router.post("/{request_id}/tracking-link")
def issue_family_tracking_link(
    request_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(
        require_roles(
            RoleName.BLOOD_BANK_OFFICER.value,
            RoleName.HOSPITAL_ADMIN.value,
            RoleName.PLATFORM_ADMIN.value,
        )
    ),
):
    req = request_service.get_request(db, request_id)
    if not _can_access_request(user, req.hospital_id):
        raise HTTPException(403, "Not your hospital request")
    if active_tracking_link(db, req.id):
        raise HTTPException(409, "A tracking link is already active. Revoke it to issue a new address.")
    raw = issue_tracking_link(db, req.id)
    log_action(db, actor_id=user.id, action="tracking.issue", entity_type="request", entity_id=req.public_code)
    db.commit()
    return {"tracking_token": raw, "public_code": req.public_code}


@router.post("/{request_id}/tracking-link/revoke")
def revoke_family_tracking_link(
    request_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(
        require_roles(
            RoleName.BLOOD_BANK_OFFICER.value,
            RoleName.HOSPITAL_ADMIN.value,
            RoleName.PLATFORM_ADMIN.value,
        )
    ),
):
    req = request_service.get_request(db, request_id)
    if not _can_access_request(user, req.hospital_id):
        raise HTTPException(403, "Not your hospital request")
    revoke_active_links(db, req.id)
    raw = issue_tracking_link(db, req.id)
    log_action(db, actor_id=user.id, action="tracking.revoke_regenerate", entity_type="request", entity_id=req.public_code)
    db.commit()
    return {"tracking_token": raw, "public_code": req.public_code, "revoked": True}


@router.post("/{request_id}/substitution", response_model=RequestOut)
def approve_substitution(
    request_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(RoleName.BLOOD_BANK_OFFICER.value, RoleName.MEDICAL_OFFICER.value)),
):
    return serialize_request(enable_substitution(db, user, request_id), db)


@router.post("/{request_id}/emergency-protocol", response_model=RequestOut)
def record_protocol(
    request_id: int,
    body: EmergencyProtocolCreate,
    db: Session = Depends(get_db),
    user: User = Depends(
        require_roles(RoleName.BLOOD_BANK_OFFICER.value, RoleName.MEDICAL_OFFICER.value, RoleName.HOSPITAL_ADMIN.value)
    ),
):
    record_emergency_protocol(db, user, request_id, body.reason)
    return serialize_request(request_service.get_request(db, request_id), db)


@router.get("/{request_id}/document")
def download_document(
    request_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(
        require_roles(
            RoleName.BLOOD_BANK_OFFICER.value,
            RoleName.MEDICAL_OFFICER.value,
            RoleName.HOSPITAL_ADMIN.value,
            RoleName.PLATFORM_ADMIN.value,
        )
    ),
):
    document, path = open_document(db, user, request_id)
    return FileResponse(path, media_type=document.content_type, filename=document.original_name)
