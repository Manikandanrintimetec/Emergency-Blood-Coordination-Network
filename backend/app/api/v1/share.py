import hashlib
import secrets

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.deps import require_roles
from app.core.enums import RoleName
from app.db.session import get_db
from app.models import Pledge, ShareLink, User
from app.services.audit_service import log_action
from app.services.request_service import get_request

router = APIRouter(tags=["share"])


class PledgeCreate(BaseModel):
    name: str
    contact: str
    blood_group: str | None = None


class PledgePatch(BaseModel):
    status: str
    notes: str | None = None


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _mask(contact: str) -> str:
    if len(contact) <= 4:
        return "****"
    return contact[:2] + "***" + contact[-2:]


@router.post("/requests/{request_id}/share")
def enable_share(
    request_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(RoleName.BLOOD_BANK_OFFICER.value, RoleName.HOSPITAL_ADMIN.value)),
):
    req = get_request(db, request_id)
    if req.hospital_id != user.hospital_id:
        raise HTTPException(403, "Not your hospital request")
    raw = secrets.token_urlsafe(20)
    link = ShareLink(request_id=req.id, token_hash=_hash(raw), enabled=True)
    db.add(link)
    log_action(db, actor_id=user.id, action="share.enable", entity_type="request", entity_id=req.public_code)
    db.commit()
    return {"share_token": raw, "note": "Pledges are not stock"}


@router.get("/requests/{request_id}/pledges")
def list_pledges(
    request_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(RoleName.BLOOD_BANK_OFFICER.value, RoleName.HOSPITAL_ADMIN.value)),
):
    req = get_request(db, request_id)
    if req.hospital_id != user.hospital_id:
        raise HTTPException(403, "Not your hospital request")
    rows = (
        db.query(Pledge)
        .join(ShareLink, Pledge.share_link_id == ShareLink.id)
        .filter(ShareLink.request_id == req.id)
        .order_by(Pledge.created_at.desc())
        .all()
    )
    return [
        {
            "id": pledge.id,
            "name": pledge.name,
            "contact_masked": pledge.contact_masked,
            "blood_group": pledge.blood_group,
            "status": pledge.status,
            "notes": pledge.notes,
        }
        for pledge in rows
    ]


@router.post("/share/{token}/pledges")
def create_pledge(token: str, body: PledgeCreate, db: Session = Depends(get_db)):
    link = db.query(ShareLink).filter(ShareLink.token_hash == _hash(token), ShareLink.enabled.is_(True)).first()
    if not link:
        raise HTTPException(404, "Share link not found")
    pledge = Pledge(
        share_link_id=link.id,
        name=body.name,
        contact_masked=_mask(body.contact),
        blood_group=body.blood_group,
        status="pledged",
    )
    db.add(pledge)
    db.commit()
    db.refresh(pledge)
    return {"id": pledge.id, "status": pledge.status, "note": "Pledge is not usable stock"}


@router.patch("/pledges/{pledge_id}")
def patch_pledge(
    pledge_id: int,
    body: PledgePatch,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(RoleName.BLOOD_BANK_OFFICER.value, RoleName.HOSPITAL_ADMIN.value)),
):
    pledge = db.query(Pledge).filter(Pledge.id == pledge_id).first()
    if not pledge:
        raise HTTPException(404, "Pledge not found")
    link = db.query(ShareLink).filter(ShareLink.id == pledge.share_link_id).first()
    if not link:
        raise HTTPException(404, "Pledge not found")
    req = get_request(db, link.request_id)
    if req.hospital_id != user.hospital_id:
        raise HTTPException(403, "Not your hospital request")
    pledge.status = body.status
    if body.notes is not None:
        pledge.notes = body.notes
    log_action(db, actor_id=user.id, action="pledge.update", entity_type="pledge", entity_id=pledge.id)
    db.commit()
    return {"id": pledge.id, "status": pledge.status}
