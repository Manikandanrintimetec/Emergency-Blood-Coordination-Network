from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.ai import ai_service
from app.core.deps import require_roles
from app.core.enums import RoleName
from app.db.session import get_db
from app.models import User
from app.services.request_service import get_request

router = APIRouter(prefix="/ai", tags=["ai"])


class DraftBody(BaseModel):
    text: str


class ChatBody(BaseModel):
    message: str


@router.post("/draft-request")
def draft_request(
    body: DraftBody,
    user: User = Depends(
        require_roles(RoleName.BLOOD_BANK_OFFICER.value, RoleName.HOSPITAL_ADMIN.value, RoleName.MEDICAL_OFFICER.value)
    ),
):
    draft = ai_service.draft_request(body.text)
    draft["message"] = "AI draft only — staff must confirm before creating a request"
    return draft


@router.get("/requests/{request_id}/summary")
def summarize(
    request_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(
        require_roles(
            RoleName.BLOOD_BANK_OFFICER.value,
            RoleName.MEDICAL_OFFICER.value,
            RoleName.HOSPITAL_ADMIN.value,
        )
    ),
):
    req = get_request(db, request_id)
    if req.hospital_id != user.hospital_id:
        raise HTTPException(403, "Not your hospital request")
    payload = {
        "units_required": req.units_required,
        "remaining_shortage": req.remaining_shortage,
        "current_radius_km": req.current_radius_km,
        "status": req.status,
    }
    return {"summary": ai_service.summarize_shortage(payload), "requires_staff_confirm": False}


@router.get("/insights")
def insights(
    db: Session = Depends(get_db),
    user: User = Depends(
        require_roles(
            RoleName.PLATFORM_ADMIN.value,
            RoleName.HOSPITAL_ADMIN.value,
            RoleName.BLOOD_BANK_OFFICER.value,
        )
    ),
):
    from datetime import date, timedelta

    from sqlalchemy import func

    from app.core.enums import OfferStatus, UnitStatus
    from app.models import BloodUnit, Hospital, Offer, Request

    expired = (
        db.query(Hospital.name, func.count(Offer.id))
        .join(Offer, Offer.hospital_id == Hospital.id)
        .filter(Offer.status == OfferStatus.EXPIRED.value)
        .group_by(Hospital.name)
        .order_by(func.count(Offer.id).desc())
        .limit(5)
        .all()
    )
    shortage = (
        db.query(Request.blood_group, func.sum(Request.remaining_shortage))
        .filter(Request.remaining_shortage > 0)
        .group_by(Request.blood_group)
        .order_by(func.sum(Request.remaining_shortage).desc())
        .all()
    )
    soon = date.today() + timedelta(days=7)
    expiring = (
        db.query(BloodUnit)
        .filter(BloodUnit.status == UnitStatus.AVAILABLE.value, BloodUnit.expires_at <= soon)
        .count()
    )
    stats = {
        "slowest_hospitals": [{"name": name, "expired_offers": count} for name, count in expired],
        "short_groups": [{"blood_group": group, "shortage": int(total)} for group, total in shortage],
        "expiring_unused": expiring,
    }
    return {"summary": ai_service.operational_insights(stats), "stats": stats}


def _insight_stats(db: Session) -> dict:
    from datetime import date, timedelta

    from sqlalchemy import func

    from app.core.enums import OfferStatus, UnitStatus
    from app.models import BloodUnit, Hospital, Offer, Request

    expired = (
        db.query(Hospital.name, func.count(Offer.id))
        .join(Offer, Offer.hospital_id == Hospital.id)
        .filter(Offer.status == OfferStatus.EXPIRED.value)
        .group_by(Hospital.name)
        .order_by(func.count(Offer.id).desc())
        .limit(5)
        .all()
    )
    shortage = (
        db.query(Request.blood_group, func.sum(Request.remaining_shortage))
        .filter(Request.remaining_shortage > 0)
        .group_by(Request.blood_group)
        .order_by(func.sum(Request.remaining_shortage).desc())
        .all()
    )
    soon = date.today() + timedelta(days=7)
    expiring = (
        db.query(BloodUnit)
        .filter(BloodUnit.status == UnitStatus.AVAILABLE.value, BloodUnit.expires_at <= soon)
        .count()
    )
    return {
        "slowest_hospitals": [{"name": name, "expired_offers": count} for name, count in expired],
        "short_groups": [{"blood_group": group, "shortage": int(total)} for group, total in shortage],
        "expiring_unused": expiring,
    }


@router.post("/chat")
def chat(
    body: ChatBody,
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
    import re

    from app.models import Request

    result = ai_service.interpret(body.message, context=_chat_context(db, user))
    if result["intent"] == "insights" and not result.get("reply"):
        summary = ai_service.operational_insights(_insight_stats(db))
        result["reply"] = summary
    elif result["intent"] == "summary" and not result.get("reply"):
        req = None
        code = re.search(r"\b(?:REQ|PUB)-\d+\b", body.message, re.I)
        if code:
            req = db.query(Request).filter(Request.public_code == code.group(0).upper()).first()
        elif user.hospital_id:
            req = (
                db.query(Request)
                .filter(Request.hospital_id == user.hospital_id)
                .order_by(Request.created_at.desc())
                .first()
            )
        if not req:
            result["reply"] = "I could not find a request to summarize."
        else:
            result["reply"] = ai_service.summarize_shortage(
                {
                    "units_required": req.units_required,
                    "remaining_shortage": req.remaining_shortage,
                    "current_radius_km": req.current_radius_km,
                    "status": req.status,
                }
            )
            result["reply"] = f"{req.public_code}: {result['reply']}"
    result["requires_staff_confirm"] = result.get("intent") == "draft"
    result.setdefault("provider", "groq" if result.get("provider") == "groq" else "local")
    return result


def _chat_context(db: Session, user: User) -> str:
    from app.models import Request

    lines = ["Use these facts when they help. Do not invent counts."]
    if user.hospital_id:
        req = (
            db.query(Request)
            .filter(Request.hospital_id == user.hospital_id)
            .order_by(Request.created_at.desc())
            .first()
        )
        if req:
            lines.append(
                f"Latest request {req.public_code}: {req.status}, "
                f"{req.units_required - req.remaining_shortage} of {req.units_required} reserved, "
                f"radius {req.current_radius_km} km, priority {req.priority}."
            )
    stats = _insight_stats(db)
    lines.append(ai_service.operational_insights(stats))
    return "\n".join(lines)
