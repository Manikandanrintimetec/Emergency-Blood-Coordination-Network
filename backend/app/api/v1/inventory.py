from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.deps import require_roles
from app.core.enums import RoleName, UnitStatus
from app.db.session import get_db
from app.models import Hospital, User
from app.schemas.inventory import FreshnessOut, UnitCreate, UnitOut
from app.services import inventory_service

router = APIRouter(prefix="/inventory", tags=["inventory"])


@router.post("/units", response_model=UnitOut)
def create_unit(
    body: UnitCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(RoleName.BLOOD_BANK_OFFICER.value, RoleName.HOSPITAL_ADMIN.value)),
):
    return inventory_service.add_unit(
        db,
        user,
        unit_code=body.unit_code,
        blood_group=body.blood_group,
        component=body.component,
        expires_at=body.expires_at,
    )


@router.get("/units", response_model=list[UnitOut])
def list_units(
    db: Session = Depends(get_db),
    user: User = Depends(
        require_roles(
            RoleName.BLOOD_BANK_OFFICER.value,
            RoleName.MEDICAL_OFFICER.value,
            RoleName.HOSPITAL_ADMIN.value,
        )
    ),
):
    if not user.hospital_id:
        return []
    return inventory_service.list_units(db, user.hospital_id)


@router.get("/freshness", response_model=FreshnessOut)
def get_freshness(
    db: Session = Depends(get_db),
    user: User = Depends(
        require_roles(
            RoleName.BLOOD_BANK_OFFICER.value,
            RoleName.MEDICAL_OFFICER.value,
            RoleName.HOSPITAL_ADMIN.value,
        )
    ),
):
    from fastapi import HTTPException

    if not user.hospital_id:
        raise HTTPException(400, "No hospital on account")
    hospital = db.query(Hospital).filter(Hospital.id == user.hospital_id).first()
    if not hospital:
        raise HTTPException(404, "Hospital not found")
    return FreshnessOut(hospital_id=hospital.id, stock_confirmed_at=hospital.stock_confirmed_at)


@router.post("/confirm-freshness", response_model=FreshnessOut)
def confirm_freshness(
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(RoleName.BLOOD_BANK_OFFICER.value, RoleName.HOSPITAL_ADMIN.value)),
):
    h = inventory_service.confirm_freshness(db, user)
    return FreshnessOut(hospital_id=h.id, stock_confirmed_at=h.stock_confirmed_at)


@router.post("/units/{unit_code}/mark-used", response_model=UnitOut)
def mark_used(
    unit_code: str,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(RoleName.BLOOD_BANK_OFFICER.value, RoleName.MEDICAL_OFFICER.value)),
):
    return inventory_service.mark_used(db, user, unit_code)


@router.post("/units/{unit_code}/mark-returned", response_model=UnitOut)
def mark_returned(
    unit_code: str,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(RoleName.BLOOD_BANK_OFFICER.value)),
):
    return inventory_service.mark_returned(db, user, unit_code)


@router.patch("/units/{unit_code}/status", response_model=UnitOut)
def patch_unit_status(
    unit_code: str,
    status: UnitStatus,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(RoleName.BLOOD_BANK_OFFICER.value, RoleName.HOSPITAL_ADMIN.value)),
):
    from fastapi import HTTPException
    from app.models import BloodUnit
    from app.services.audit_service import log_action

    unit = db.query(BloodUnit).filter(BloodUnit.unit_code == unit_code).first()
    if not unit or unit.hospital_id != user.hospital_id:
        raise HTTPException(404, "Unit not found")
    unit.status = status.value
    log_action(db, actor_id=user.id, action="unit.status", entity_type="blood_unit", entity_id=unit_code, meta={"status": status.value})
    db.commit()
    db.refresh(unit)
    return unit
