from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.ai import ai_service
from app.core.deps import require_roles
from app.core.enums import RoleName
from app.db.session import get_db
from app.models import User
from app.services import assistant_service

router = APIRouter(prefix="/ai", tags=["ai"])


class DraftBody(BaseModel):
    text: str = Field(max_length=2000)
    utc_offset_minutes: int | None = Field(default=None, ge=-720, le=840)


class ChatBody(BaseModel):
    message: str = Field(max_length=2000)
    utc_offset_minutes: int | None = Field(default=None, ge=-720, le=840)


@router.post("/draft-request")
def draft_request(
    body: DraftBody,
    user: User = Depends(
        require_roles(RoleName.BLOOD_BANK_OFFICER.value, RoleName.HOSPITAL_ADMIN.value, RoleName.MEDICAL_OFFICER.value)
    ),
):
    draft = ai_service.draft_request(body.text, body.utc_offset_minutes)
    draft["message"] = "AI draft only — staff must confirm before creating a request"
    return draft


@router.get("/requests/{request_id}/summary")
def summarize(
    request_id: int,
    utc_offset_minutes: int | None = Query(default=None, ge=-720, le=840),
    db: Session = Depends(get_db),
    user: User = Depends(
        require_roles(
            RoleName.BLOOD_BANK_OFFICER.value,
            RoleName.MEDICAL_OFFICER.value,
            RoleName.HOSPITAL_ADMIN.value,
        )
    ),
):
    summary = assistant_service.summarize_request(db, user, request_id, utc_offset_minutes)
    return {"summary": summary, "requires_staff_confirm": False}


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
    stats = assistant_service.insight_stats(db)
    return {"summary": ai_service.operational_insights(stats), "stats": stats}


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
    return assistant_service.chat(db, user, body.message, body.utc_offset_minutes)
