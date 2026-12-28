"""Read-only look at what is in the database the backend points at. Changes nothing.

Run from the backend folder:  python -m diagnostics.check_data
"""

from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import inspect, text  # noqa: E402

from app.db.session import SessionLocal, engine  # noqa: E402
from app.models import BloodUnit, Hospital, Request, Reservation, User  # noqa: E402


def main() -> None:
    url = engine.url
    print(f"Database : {url.get_backend_name()} @ {url.host or 'file'}:{url.port or ''} / {url.database}")
    tables = inspect(engine).get_table_names()
    if "users" not in tables:
        print("No tables yet. Run:  python -m alembic upgrade head   then   python -m app.seed")
        return
    db = SessionLocal()
    try:
        print(f"Tables   : {len(tables)}")
        hospitals = db.query(Hospital).order_by(Hospital.id).all()
        print(f"\nHospitals ({len(hospitals)})")
        for h in hospitals:
            units = Counter(u.status for u in db.query(BloodUnit).filter(BloodUnit.hospital_id == h.id))
            print(f"  {h.id}. {h.name:<26} {h.status:<10} units: {dict(units) or 'none'}")
        users = db.query(User).order_by(User.id).all()
        print(f"\nUsers ({len(users)})  [passwords are never shown]")
        for u in users:
            roles = ", ".join(r.role for r in u.roles) if hasattr(u, "roles") else ""
            print(f"  {u.id}. {u.email:<28} {roles:<22} hospital_id={u.hospital_id}")
        print(f"\nRequests     : {db.query(Request).count()}")
        print(f"Reservations : {db.query(Reservation).count()}")
        live = db.execute(
            text("SELECT unit_id, COUNT(*) FROM reservations WHERE status IN ('Active','Committed') GROUP BY unit_id HAVING COUNT(*) > 1")
        ).all()
        print(f"Units with more than one live reservation: {len(live)}")
        if engine.dialect.name == "postgresql":
            idx = db.execute(
                text("SELECT indexname FROM pg_indexes WHERE tablename='reservations' AND indexname='uq_reservations_live_unit'")
            ).all()
            old = db.execute(
                text(
                    "SELECT conname FROM pg_constraint WHERE conrelid='reservations'::regclass AND contype='u'"
                )
            ).all()
            print(f"New reservation index present : {'yes' if idx else 'NO - run diagnostics.fix_reservation_index'}")
            print(f"Old one-per-unit constraint   : {'STILL THERE - run diagnostics.fix_reservation_index' if old else 'gone'}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
