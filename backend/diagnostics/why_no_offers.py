"""Read-only: explains why a request got no hospital offers. Changes nothing.

Run from the backend folder:  python -m diagnostics.why_no_offers REQ-1004
"""

from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db.session import SessionLocal  # noqa: E402
from app.models import BloodUnit, Hospital, Offer, Request  # noqa: E402
from app.services.config_service import get_or_create_config  # noqa: E402
from app.rules.geo import haversine_km  # noqa: E402
from app.rules.matching import stock_fresh_enough, unit_is_offerable  # noqa: E402


def main(code: str) -> None:
    db = SessionLocal()
    try:
        req = db.query(Request).filter(Request.public_code == code).first()
        if not req:
            print(f"No request {code}")
            return
        cfg = get_or_create_config(db)
        me = db.get(Hospital, req.hospital_id)
        print(f"{req.public_code}: {req.blood_group} {req.component} x{req.units_required}, {req.priority}, status={req.status}")
        print(f"Requesting hospital: {me.name}\n")
        offered = {o.hospital_id for o in db.query(Offer).filter(Offer.request_id == req.id)}
        now = datetime.now(timezone.utc)
        for h in db.query(Hospital).filter(Hospital.id != me.id).order_by(Hospital.id):
            dist = haversine_km(me.latitude, me.longitude, h.latitude, h.longitude)
            units = (
                db.query(BloodUnit)
                .filter(BloodUnit.hospital_id == h.id, BloodUnit.blood_group == req.blood_group,
                        BloodUnit.component == req.component, BloodUnit.status == "Available")
                .all()
            )
            age = (now - h.stock_confirmed_at.replace(tzinfo=h.stock_confirmed_at.tzinfo or timezone.utc)).total_seconds() / 3600 if h.stock_confirmed_at else None
            reasons = []
            if h.status != "active":
                reasons.append(f"status is {h.status}")
            if h.id in offered:
                reasons.append("already offered for this request")
            if not units:
                reasons.append(f"no Available {req.blood_group} {req.component} units")
            if not stock_fresh_enough(h, cfg):
                reasons.append(f"stock list is stale ({age:.0f} h old; limit {cfg.stale_stock_exclude_hours} h)" if age is not None else "stock never confirmed")
            print(f"  {h.name:<28} {dist:6.1f} km  units={len(units)}  stock confirmed {age:.0f} h ago" if age is not None else f"  {h.name}")
            print(f"      -> {'ELIGIBLE' if not reasons else 'skipped: ' + '; '.join(reasons)}")
    finally:
        db.close()


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "REQ-1004")
