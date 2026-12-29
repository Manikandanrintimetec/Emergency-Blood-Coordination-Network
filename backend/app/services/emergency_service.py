"""Record that the hospital followed its own emergency protocol. The app never authorises release."""

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.enums import Priority, RoleName
from app.models import EmergencyRelease, Request, User
from app.services.audit_service import log_action
from app.services.fulfilment_orchestrator import hospital_search_exhausted
from app.services.request_service import get_request


def emergency_record(db: Session, request_id: int) -> EmergencyRelease | None:
    return db.query(EmergencyRelease).filter(EmergencyRelease.request_id == request_id).first()


def record_emergency_protocol(db: Session, user: User, request_id: int, reason: str) -> EmergencyRelease:
    req = get_request(db, request_id)
    if req.hospital_id != user.hospital_id:
        raise HTTPException(403, "Not your hospital request")
    if req.priority != Priority.CRITICAL.value:
        raise HTTPException(400, "An emergency protocol record is only for a critical request")
    if req.remaining_shortage <= 0:
        raise HTTPException(400, "This request is no longer short")
    if not hospital_search_exhausted(db, req):
        raise HTTPException(400, "Record the hospital protocol after the hospital search is finished")
    if emergency_record(db, req.id):
        raise HTTPException(409, "An emergency protocol record already exists for this request")
    row = EmergencyRelease(request_id=req.id, recorded_by_id=user.id, reason=reason.strip())
    db.add(row)
    log_action(
        db,
        actor_id=user.id,
        action="request.emergency_protocol",
        entity_type="request",
        entity_id=req.public_code,
        meta={"reason": reason.strip(), "authorises_release": False},
        hospital_id=req.hospital_id,
    )
    db.commit()
    db.refresh(row)
    return row


def can_record_emergency(user: User) -> bool:
    roles = {role.role for role in user.roles}
    return bool(roles & {RoleName.BLOOD_BANK_OFFICER.value, RoleName.MEDICAL_OFFICER.value, RoleName.HOSPITAL_ADMIN.value})
