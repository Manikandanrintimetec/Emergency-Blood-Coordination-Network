from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session, joinedload

from app.core.deps import get_current_user
from app.db.session import get_db
from app.models import Hospital, Notification, Offer, Request, User
from app.rules.geo import haversine_km
from app.services.config_service import get_or_create_config
from app.services.escalation_service import _timeout_minutes, request_alert_body

router = APIRouter(prefix="/notifications", tags=["notifications"])


def _alert_body(db: Session, user: User, note: Notification) -> str:
    if not note.title.startswith("Blood request ") or not user.hospital_id:
        return note.body
    public_code = note.title.removeprefix("Blood request ").strip()
    req = (
        db.query(Request)
        .options(joinedload(Request.hospital))
        .filter(Request.public_code == public_code)
        .first()
    )
    if not req or not req.hospital:
        return note.body
    offer = (
        db.query(Offer)
        .filter(Offer.request_id == req.id, Offer.hospital_id == user.hospital_id)
        .order_by(Offer.id.desc())
        .first()
    )
    if not offer:
        return note.body
    cfg = get_or_create_config(db)
    receiving = db.query(Hospital).filter(Hospital.id == user.hospital_id).first()
    distance = 0.0
    if receiving:
        distance = haversine_km(
            req.hospital.latitude,
            req.hospital.longitude,
            receiving.latitude,
            receiving.longitude,
        )
    return request_alert_body(
        req,
        from_hospital=req.hospital.name,
        units=offer.units_requested,
        radius_km=offer.radius_km,
        distance_km=distance,
        timeout_minutes=_timeout_minutes(req.priority, cfg),
        respond_by=offer.expires_at,
    )


@router.get("")
def list_notifications(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    q = db.query(Notification).order_by(Notification.created_at.desc())
    if user.hospital_id:
        rows = q.filter(
            (Notification.user_id == user.id) | (Notification.hospital_id == user.hospital_id)
        ).limit(50).all()
    else:
        rows = q.filter(Notification.user_id == user.id).limit(50).all()
    return [
        {
            "id": n.id,
            "title": n.title,
            "body": _alert_body(db, user, n),
            "is_read": n.is_read,
            "created_at": n.created_at,
        }
        for n in rows
    ]


def _can_read_notification(user: User, note: Notification) -> bool:
    if note.user_id == user.id:
        return True
    return bool(user.hospital_id and note.hospital_id == user.hospital_id)


@router.post("/{notification_id}/read")
def mark_read(
    notification_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    n = db.query(Notification).filter(Notification.id == notification_id).first()
    if not n or not _can_read_notification(user, n):
        return {"ok": False}
    n.is_read = True
    db.commit()
    return {"ok": True}
