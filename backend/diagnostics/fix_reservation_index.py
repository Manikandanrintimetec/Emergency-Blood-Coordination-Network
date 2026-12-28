"""One-off: upgrade an existing database to the "one LIVE reservation per unit" rule.

Older databases have a plain UNIQUE constraint on reservations.unit_id, which stops a released
or expired unit from ever being reserved again (the request then fails with a 500).
This swaps it for a partial unique index. Safe to run more than once.

Run from the backend folder:  python -m diagnostics.fix_reservation_index
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import inspect, text  # noqa: E402

from app.db.session import engine  # noqa: E402

LIVE = "status IN ('Active', 'Committed')"


def main() -> None:
    insp = inspect(engine)
    if "reservations" not in insp.get_table_names():
        print("No reservations table yet. Nothing to do (a fresh database already has the new rule).")
        return
    old = [u["name"] for u in insp.get_unique_constraints("reservations") if u["column_names"] == ["unit_id"]]
    with engine.begin() as conn:
        if engine.dialect.name == "postgresql":
            for name in old:
                conn.execute(text(f'ALTER TABLE reservations DROP CONSTRAINT "{name}"'))
                print(f"Dropped old constraint {name}")
        elif old:
            print("SQLite cannot drop a constraint in place. Delete the .db file and start again.")
            return
        conn.execute(
            text(f"CREATE UNIQUE INDEX IF NOT EXISTS uq_reservations_live_unit ON reservations (unit_id) WHERE {LIVE}")
        )
    print("Done: one live reservation per unit; released and expired reservations are history.")


if __name__ == "__main__":
    main()
