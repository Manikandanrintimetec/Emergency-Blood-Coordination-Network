from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session, joinedload

from app.api.serializers import offer_to_out
from app.core.deps import require_roles
from app.core.enums import RoleName
from app.db.session import get_db
from app.models import Offer, User
from app.schemas.requests import OfferAccept, OfferOut, OfferReject
from app.services import offer_reservation_service

router = APIRouter(prefix="/offers", tags=["offers"])


@router.get("/inbox")
def inbox(
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(RoleName.BLOOD_BANK_OFFICER.value, RoleName.HOSPITAL_ADMIN.value)),
):
    if not user.hospital_id:
        return []
    result = []
    for o in offer_reservation_service.inbox_for_hospital(db, user.hospital_id):
        item = offer_to_out(o).model_dump()
        item["request_code"] = o.request.public_code if o.request else None
        item["blood_group"] = o.request.blood_group if o.request else None
        item["component"] = o.request.component if o.request else None
        item["priority"] = o.request.priority if o.request else None
        item["from_hospital"] = o.request.hospital.name if o.request and o.request.hospital else None
        item["allow_compatible_substitution"] = bool(o.request.allow_compatible_substitution) if o.request else False
        result.append(item)
    return result


@router.post("/{offer_id}/accept", response_model=OfferOut)
def accept(
    offer_id: int,
    body: OfferAccept,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(RoleName.BLOOD_BANK_OFFICER.value, RoleName.HOSPITAL_ADMIN.value)),
):
    offer = offer_reservation_service.accept_offer(db, user, offer_id, body.unit_codes)
    offer = db.query(Offer).options(joinedload(Offer.hospital)).filter(Offer.id == offer.id).first()
    return offer_to_out(offer)


@router.post("/{offer_id}/reject", response_model=OfferOut)
def reject(
    offer_id: int,
    body: OfferReject,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(RoleName.BLOOD_BANK_OFFICER.value, RoleName.HOSPITAL_ADMIN.value)),
):
    offer = offer_reservation_service.reject_offer(db, user, offer_id, body.reason)
    offer = db.query(Offer).options(joinedload(Offer.hospital)).filter(Offer.id == offer.id).first()
    return offer_to_out(offer)
