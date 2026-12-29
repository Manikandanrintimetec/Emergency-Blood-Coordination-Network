from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.deps import require_roles
from app.core.enums import RoleName
from app.db.session import get_db
from app.models import Pledge, User
from app.schemas.share import PledgeCreate, PledgePatch, PledgeReschedule
from app.services import pledge_service

router = APIRouter(tags=["share"])

_staff = require_roles(RoleName.BLOOD_BANK_OFFICER.value, RoleName.HOSPITAL_ADMIN.value)


@router.post("/requests/{request_id}/share")
def enable_share(request_id: int, db: Session = Depends(get_db), user: User = Depends(_staff)):
    return pledge_service.enable_share_link(db, user, request_id)


@router.get("/requests/{request_id}/pledges")
def list_pledges(request_id: int, db: Session = Depends(get_db), user: User = Depends(_staff)):
    return pledge_service.list_pledges(db, user, request_id)


@router.get("/requests/{request_id}/pledges/scheduling")
def pledge_scheduling(request_id: int, db: Session = Depends(get_db), user: User = Depends(_staff)):
    return pledge_service.scheduling_options(db, user, request_id)


@router.get("/share/{token}")
def share_details(token: str, db: Session = Depends(get_db)):
    return pledge_service.share_details(db, token)


@router.post("/share/{token}/pledges")
def create_pledge(token: str, body: PledgeCreate, db: Session = Depends(get_db)):
    pledge = pledge_service.create_pledge(
        db, token, name=body.name, contact=body.contact, blood_group=body.blood_group, consent=body.consent
    )
    return {"id": pledge.id, "status": pledge.status, "note": "Pledge is not usable stock"}


@router.post("/pledges/{pledge_id}/contact")
def reveal_contact(pledge_id: int, db: Session = Depends(get_db), user: User = Depends(_staff)):
    return {"contact": pledge_service.reveal_pledge_contact(db, user, pledge_id)}


@router.patch("/pledges/{pledge_id}")
def patch_pledge(pledge_id: int, body: PledgePatch, db: Session = Depends(get_db), user: User = Depends(_staff)):
    pledge = pledge_service.update_pledge(
        db,
        user,
        pledge_id,
        status=body.status,
        notes=body.notes,
        slot_at=body.slot_at,
        blood_centre_id=body.blood_centre_id,
    )
    return _pledge_state(pledge)


@router.patch("/pledges/{pledge_id}/appointment")
def reschedule_pledge(
    pledge_id: int, body: PledgeReschedule, db: Session = Depends(get_db), user: User = Depends(_staff)
):
    return _pledge_state(
        pledge_service.reschedule_pledge(
            db, user, pledge_id, slot_at=body.slot_at, blood_centre_id=body.blood_centre_id
        )
    )


@router.post("/pledges/{pledge_id}/appointment/cancel")
def cancel_pledge_appointment(pledge_id: int, db: Session = Depends(get_db), user: User = Depends(_staff)):
    return _pledge_state(pledge_service.cancel_pledge_appointment(db, user, pledge_id))


def _pledge_state(pledge: Pledge) -> dict:
    return {"id": pledge.id, "status": pledge.status, "appointment_id": pledge.appointment_id}
