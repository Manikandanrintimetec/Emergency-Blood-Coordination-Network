import json
from typing import Any

from sqlalchemy.orm import Session

from app.models import AuditLog


def log_action(
    db: Session,
    *,
    actor_id: int | None,
    action: str,
    entity_type: str,
    entity_id: str | int,
    meta: dict[str, Any] | None = None,
    hospital_id: int | None = None,
) -> None:
    """Record an action. Pass hospital_id for system actions so that hospital's staff can see them."""
    db.add(
        AuditLog(
            actor_id=actor_id,
            hospital_id=hospital_id,
            action=action,
            entity_type=entity_type,
            entity_id=str(entity_id),
            meta_json=json.dumps(meta) if meta else None,
        )
    )
