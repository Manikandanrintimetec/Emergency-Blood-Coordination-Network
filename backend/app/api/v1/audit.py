from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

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
    q = db.query(AuditLog)
    if RoleName.PLATFORM_ADMIN.value not in {r.role for r in user.roles}:
        if not user.hospital_id:
            return []
        q = q.join(User, AuditLog.actor_id == User.id).filter(User.hospital_id == user.hospital_id)
    rows = q.order_by(AuditLog.created_at.desc()).limit(min(limit, 500)).all()
    return [
        {
            "id": a.id,
            "actor_id": a.actor_id,
            "action": a.action,
            "entity_type": a.entity_type,
            "entity_id": a.entity_id,
            "meta_json": a.meta_json,
            "created_at": a.created_at,
        }
        for a in rows
    ]
