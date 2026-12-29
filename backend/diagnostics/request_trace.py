"""Read-only: prints the full history of one request (offers, reservations, transfers, audit). Changes nothing.

Run from the backend folder:  python -m diagnostics.request_trace REQ-1004
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db.session import SessionLocal  # noqa: E402
from app.models import Hospital, Offer, Request, Reservation, Transfer  # noqa: E402


def main(code: str) -> None:
    db = SessionLocal()
    try:
        req = db.query(Request).filter(Request.public_code == code).first()
        if not req:
            print(f"No request {code}")
            return
        name = lambda hid: (db.get(Hospital, hid).name if hid else "-")
        print(f"{req.public_code} status={req.status} needs={req.units_required} wave={getattr(req, 'current_wave', '?')} radius={getattr(req, 'current_radius_km', '?')}")
        print("\nReservations:")
        for r in db.query(Reservation).filter(Reservation.request_id == req.id):
            print(f"  id={r.id} unit={r.unit_id} status={r.status} held_for={name(r.hospital_id)} unit_now_at={name(r.unit.hospital_id)} created={r.created_at}")
        print("\nOffers:")
        for o in db.query(Offer).filter(Offer.request_id == req.id):
            print(f"  id={o.id} to={name(o.hospital_id)} status={o.status} created={o.created_at}")
        print("\nTransfers:")
        res_ids = [r.id for r in db.query(Reservation).filter(Reservation.request_id == req.id)]
        for t in db.query(Transfer).filter(Transfer.reservation_id.in_(res_ids)):
            print(f"  id={t.id} {name(t.from_hospital_id)} -> {name(t.to_hospital_id)} status={t.status}")
    finally:
        db.close()


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "REQ-1004")
