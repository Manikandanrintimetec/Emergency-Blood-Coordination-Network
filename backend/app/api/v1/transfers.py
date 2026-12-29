from fastapi import APIRouter, Body, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session, joinedload

from app.core.deps import require_roles
from app.core.enums import RoleName, TransferStatus
from app.db.session import get_db
from app.models import Hospital, Transfer, User
from app.services import release_transfer_service


class CrossmatchBody(BaseModel):
    disposition: str = "available"

router = APIRouter(prefix="/transfers", tags=["transfers"])


@router.get("")
def list_transfers(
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
    from app.models import Reservation

    rows = (
        db.query(Transfer)
        .options(joinedload(Transfer.reservation).joinedload(Reservation.unit))
        .filter(
            (Transfer.from_hospital_id == user.hospital_id) | (Transfer.to_hospital_id == user.hospital_id),
            Transfer.status != TransferStatus.FAILED.value,
        )
        .all()
    )
    hospital_ids = {t.from_hospital_id for t in rows} | {t.to_hospital_id for t in rows}
    hospitals = {
        h.id: h.name
        for h in db.query(Hospital).filter(Hospital.id.in_(hospital_ids)).all()
    } if hospital_ids else {}
    return [
        {
            "id": t.id,
            "reservation_id": t.reservation_id,
            "from_hospital_id": t.from_hospital_id,
            "to_hospital_id": t.to_hospital_id,
            "from_hospital_name": hospitals.get(t.from_hospital_id),
            "to_hospital_name": hospitals.get(t.to_hospital_id),
            "status": t.status,
            "dispatched_at": t.dispatched_at,
            "received_at": t.received_at,
            "unit_code": t.reservation.unit.unit_code if t.reservation and t.reservation.unit else None,
        }
        for t in rows
    ]


@router.post("/{transfer_id}/dispatch")
def dispatch(
    transfer_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(RoleName.BLOOD_BANK_OFFICER.value)),
):
    t = release_transfer_service.dispatch_transfer(db, user, transfer_id)
    return {"id": t.id, "status": t.status, "dispatched_at": t.dispatched_at}


@router.post("/{transfer_id}/receive")
def receive(
    transfer_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(RoleName.BLOOD_BANK_OFFICER.value)),
):
    t = release_transfer_service.receive_transfer(db, user, transfer_id)
    return {"id": t.id, "status": t.status, "received_at": t.received_at}


@router.post("/reservations/{reservation_id}/crossmatch-fail")
def crossmatch_fail(
    reservation_id: int,
    body: CrossmatchBody = Body(default_factory=CrossmatchBody),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(RoleName.BLOOD_BANK_OFFICER.value, RoleName.MEDICAL_OFFICER.value)),
):
    return release_transfer_service.crossmatch_fail(db, user, reservation_id, body.disposition)
