from fastapi import APIRouter, Depends
from sqlalchemy import or_
from sqlalchemy.orm import Session, selectinload

from app.core.deps import require_roles
from app.core.enums import RoleName
from app.db.session import get_db
from app.models import AuditLog, User

router = APIRouter(prefix="/audit-logs", tags=["audit"])


@router.get("")
def list_audit(
    limit: int = 100,
    db: Session = Depends(get_db),
    user: User = Depends(
        require_roles(
            RoleName.PLATFORM_ADMIN.value,
            RoleName.HOSPITAL_ADMIN.value,
            RoleName.BLOOD_BANK_OFFICER.value,
            RoleName.MEDICAL_OFFICER.value,
        )
    ),
):
    q = db.query(AuditLog, User).outerjoin(User, AuditLog.actor_id == User.id).options(selectinload(User.roles))
    platform = RoleName.PLATFORM_ADMIN.value in {r.role for r in user.roles}
    if not platform:
        if not user.hospital_id:
            return []
        q = q.filter(or_(User.hospital_id == user.hospital_id, AuditLog.hospital_id == user.hospital_id))
    rows = q.order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(max(1, min(limit, 500))).all()
    return [
        {
            "id": a.id,
            "actor_id": a.actor_id,
            "actor_name": _actor_name(actor, user, platform),
            "action": a.action,
            "entity_type": a.entity_type,
            "entity_id": a.entity_id,
            "meta_json": a.meta_json,
            "created_at": a.created_at,
        }
        for a, actor in rows
    ]


def _actor_name(actor: User | None, viewer: User, platform: bool) -> str:
    if actor is None:
        return "System"
    if platform or actor.hospital_id == viewer.hospital_id:
        return actor.full_name
    roles = {r.role for r in actor.roles}
    if RoleName.PLATFORM_ADMIN.value in roles:
        return "Platform admin"
    if RoleName.DONOR.value in roles:
        return "Donor"
    return "Other hospital"
