from fastapi import APIRouter, Body, Depends
from pydantic import BaseModel, Field, model_validator
from sqlalchemy.orm import Session

from app.core.deps import require_roles
from app.core.enums import RoleName, ScreeningDecision
from app.db.session import get_db
from app.models import User
from app.schemas.common import InputModel
from app.services import donation_testing_service

router = APIRouter(tags=["donations"])


class CheckInBody(BaseModel):
    weight_kg: float = Field(ge=20, le=300)
    systolic_bp: int = Field(ge=60, le=260)
    diastolic_bp: int = Field(ge=30, le=160)
    pulse_bpm: int = Field(ge=30, le=220)
    temperature_c: float = Field(ge=30, le=45)

    @model_validator(mode="after")
    def systolic_above_diastolic(self):
        if self.systolic_bp <= self.diastolic_bp:
            raise ValueError("Systolic blood pressure must be higher than diastolic")
        return self


class ScreeningBody(InputModel):
    questionnaire_complete: bool
    identity_verified: bool
    haemoglobin_g_dl: float = Field(gt=0, le=30)
    decision: ScreeningDecision


class CollectBody(BaseModel):
    unit_code: str


class TestResultsBody(BaseModel):
    grouping_ok: bool
    infection_screen_ok: bool
    notes: str | None = None


class ClearanceBody(BaseModel):
    request_id: int | None = None


@router.get("/donations/appointments")
def list_appointments(
    db: Session = Depends(get_db),
    user: User = Depends(
        require_roles(RoleName.BLOOD_BANK_OFFICER.value, RoleName.MEDICAL_OFFICER.value, RoleName.LAB_TECHNICIAN.value)
    ),
):
    return donation_testing_service.list_appointments(db, user)


@router.post("/donations/appointments/{appointment_id}/check-in")
def check_in(
    appointment_id: int,
    body: CheckInBody | None = Body(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(RoleName.BLOOD_BANK_OFFICER.value, RoleName.LAB_TECHNICIAN.value)),
):
    measurements = body.model_dump() if body else None
    appointment = donation_testing_service.check_in(db, user, appointment_id, measurements)
    return {
        "id": appointment.id,
        "status": appointment.status,
        "measurements": donation_testing_service.checkin_measurements(appointment),
    }


@router.post("/donations/appointments/{appointment_id}/no-show")
def no_show(
    appointment_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(RoleName.BLOOD_BANK_OFFICER.value, RoleName.LAB_TECHNICIAN.value)),
):
    appointment = donation_testing_service.mark_no_show(db, user, appointment_id)
    return {"id": appointment.id, "status": appointment.status}


@router.post("/donations/appointments/{appointment_id}/screening")
def screening(
    appointment_id: int,
    body: ScreeningBody,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(RoleName.MEDICAL_OFFICER.value)),
):
    s = donation_testing_service.record_screening(
        db,
        user,
        appointment_id,
        questionnaire_complete=body.questionnaire_complete,
        haemoglobin_g_dl=body.haemoglobin_g_dl,
        decision=body.decision,
        identity_verified=body.identity_verified,
    )
    return {"id": s.id, "decision": s.decision, "identity_verified": s.identity_verified}


@router.post("/donations/appointments/{appointment_id}/collect")
def collect(
    appointment_id: int,
    body: CollectBody,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(RoleName.BLOOD_BANK_OFFICER.value, RoleName.LAB_TECHNICIAN.value)),
):
    unit = donation_testing_service.collect_donation(db, user, appointment_id, body.unit_code)
    return {"unit_code": unit.unit_code, "status": unit.status}


@router.post("/inventory/units/{unit_code}/test-results")
def test_results(
    unit_code: str,
    body: TestResultsBody,
    db: Session = Depends(get_db),
    user: User = Depends(
        require_roles(RoleName.BLOOD_BANK_OFFICER.value, RoleName.MEDICAL_OFFICER.value, RoleName.LAB_TECHNICIAN.value)
    ),
):
    r = donation_testing_service.record_test_results(
        db,
        user,
        unit_code,
        grouping_ok=body.grouping_ok,
        infection_screen_ok=body.infection_screen_ok,
        notes=body.notes,
    )
    return {"id": r.id, "grouping_ok": r.grouping_ok, "infection_screen_ok": r.infection_screen_ok}


@router.post("/inventory/units/{unit_code}/test-clearance")
def clearance(
    unit_code: str,
    body: ClearanceBody,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(RoleName.MEDICAL_OFFICER.value)),
):
    return donation_testing_service.clear_unit_and_reserve(db, user, unit_code, body.request_id)
