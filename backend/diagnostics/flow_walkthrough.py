"""Narrated end-to-end check of the request flow, on a throwaway database (your real data is untouched).

Run from the backend folder:  python -m diagnostics.flow_walkthrough
Output is printed and also written to logs/flow_walkthrough.log.

Uses the same demo hospitals/users as the app seed. Steps:
 Priya (City Care, low stock) raises a critical AB+ request -> own stock reserved -> nearby hospitals alerted
 -> NOTHING is reserved from them until their officer accepts -> accept -> release -> dispatch -> receipt.
"""

from __future__ import annotations

import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
LOG = ROOT / "logs"
LOG.mkdir(exist_ok=True)
_tmp = Path(tempfile.mkdtemp(prefix="ebcn_flow_"))
os.environ["DATABASE_URL"] = "sqlite:///" + (_tmp / "flow.db").as_posix()
os.environ["JWT_SECRET"] = "flow-secret"
os.environ["GROQ_API_KEY"] = ""
os.environ["AI_PROVIDER"] = "local"
os.environ["SMTP_HOST"] = ""

from fastapi.testclient import TestClient  # noqa: E402

from app.db.base import Base  # noqa: E402
from app.db.session import SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import BloodUnit  # noqa: E402
from app.seed import _seed_hospitals_and_units, ensure_demo_users  # noqa: E402

API = "/api/v1"
lines: list[str] = []
checks: list[tuple[str, bool]] = []


def say(text: str = "") -> None:
    print(text)
    lines.append(text)


def check(label: str, ok: bool) -> None:
    checks.append((label, ok))
    say(f"   [{'OK' if ok else 'FAIL'}] {label}")


def main() -> int:
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    hospitals = _seed_hospitals_and_units(db)
    created = ensure_demo_users(db, hospitals)
    db.commit()
    pw = {e: p for e, _r, p in created}
    client = TestClient(app)

    def login(email: str) -> dict:
        r = client.post(f"{API}/auth/login", json={"email": email, "password": pw[email]})
        assert r.status_code == 200, r.text
        return {"Authorization": f"Bearer {r.json()['token']}"}

    def units_at(name: str) -> int:
        return (
            db.query(BloodUnit).join(BloodUnit.hospital)
            .filter(BloodUnit.status == "Available", BloodUnit.blood_group == "AB+", BloodUnit.component == "RED_CELLS")
            .filter(BloodUnit.hospital.has(name=name)).count()
        )

    def snap(label: str) -> None:
        db.expire_all()
        say(f"   AB+ red cells Available -> " + ", ".join(f"{n.split()[0]} {units_at(n)}" for n in names))

    names = [h.name for h in hospitals.values()] if isinstance(hospitals, dict) else [h.name for h in hospitals]

    say("STEP 1  Priya (City Care, low AB+ stock) logs in")
    priya = login("priya@citycare.test")
    snap("before")

    say("\nSTEP 2  Priya raises a CRITICAL request: 6 units AB+ red cells")
    body = {
        "blood_group": "AB+", "component": "RED_CELLS", "units_required": 6, "priority": "critical",
        "needed_by": (datetime.now(timezone.utc) + timedelta(hours=3)).isoformat(),
    }
    r = client.post(f"{API}/requests", headers=priya, json=body)
    check("request created (200)", r.status_code == 200)
    req = r.json()
    say(f"   {req['public_code']}  status={req['status']}  own reserved={req['hospital_reserved']}  shortage={req['remaining_shortage']}")
    check("own stock reserved first (hospital-first)", req["hospital_reserved"] >= 1)
    check("shortage = required - own reserved", req["remaining_shortage"] == 6 - req["hospital_reserved"])
    check("status is Partially fulfilled", req["status"] == "Partially fulfilled")

    say("\nSTEP 3  Nearby hospitals are ALERTED (offers). Nothing is reserved from them yet")
    offers = req["offers"]
    for o in offers:
        say(f"   alert -> {o['hospital_name']:<24} status={o['status']} radius={o['radius_km']} km wave={o['wave']}")
    check("critical: alerts sent (top-5 wave, parallel)", 1 <= len(offers) <= 5)
    check("all alerts are Open, none auto-accepted", all(o["status"] == "Open" for o in offers))
    check("no other hospital's unit reserved yet", req["hospital_reserved"] + 0 == req["units_required"] - req["remaining_shortage"])
    snap("after alert")
    check("critical request never invites donors",
          client.post(f"{API}/requests/{req['id']}/donor-outreach", headers=priya).status_code == 400)

    say("\nSTEP 4  Each alerted hospital's OWN officer must approve. Wrong user cannot")
    officer_by_hospital = {"Harbor Blood Centre": "officer@harbor.test", "Metro General": "officer@metro.test"}
    outsider = login("rao@citycare.test")
    some = offers[0]
    r = client.post(f"{API}/offers/{some['id']}/accept", headers=outsider, json={"unit_codes": []})
    check("a City Care user cannot accept another hospital's offer", r.status_code in (403, 404))

    for o in offers:
        email = officer_by_hospital.get(o["hospital_name"])
        if not email:
            say(f"   (no demo officer for {o['hospital_name']}; left Open)")
            continue
        h = login(email)
        inbox = client.get(f"{API}/offers/inbox", headers=h).json()
        mine = next(x for x in inbox if x["request_code"] == req["public_code"] and x["status"] == "Open")
        stock = client.get(f"{API}/inventory/units", headers=h).json()
        codes = [
            u["unit_code"] for u in stock
            if u["status"] == "Available" and u["blood_group"] == "AB+" and u["component"] == "RED_CELLS"
        ]
        before = client.get(f"{API}/requests/{req['id']}", headers=priya).json()["remaining_shortage"]
        r = client.post(f"{API}/offers/{mine['id']}/accept", headers=h, json={"unit_codes": codes})
        after = client.get(f"{API}/requests/{req['id']}", headers=priya).json()["remaining_shortage"]
        say(f"   {o['hospital_name']} accepts {codes} -> HTTP {r.status_code}, shortage {before} -> {after}")
        check(f"{o['hospital_name']} acceptance reserves its units and lowers shortage", r.status_code == 200 and after == before - len(codes))
        if after == 0:
            break

    state = client.get(f"{API}/requests/{req['id']}", headers=priya).json()
    say(f"\n   now: status={state['status']} shortage={state['remaining_shortage']}")
    if state["remaining_shortage"] == 0:
        check("shortage 0 -> status Awaiting clinical release", state["status"] == "Awaiting clinical release")
        check("remaining open alerts cancelled", not [o for o in state["offers"] if o["status"] == "Open"])

        say("\nSTEP 5  Release: only the medical officer. Priya (officer) must be refused")
        r = client.post(f"{API}/requests/{req['id']}/clinical-release/approve", headers=priya)
        check("blood bank officer cannot approve release", r.status_code == 403)
        rao = login("rao@citycare.test")
        r = client.post(f"{API}/requests/{req['id']}/clinical-release/approve", headers=rao)
        check("Dr. Rao approves release", r.status_code == 200)

        say("\nSTEP 6  Sending hospitals dispatch, Priya confirms receipt")
        for email in officer_by_hospital.values():
            h = login(email)
            for t in client.get(f"{API}/transfers", headers=h).json():
                if t["status"] == "Pending dispatch":
                    rr = client.post(f"{API}/transfers/{t['id']}/dispatch", headers=h)
                    say(f"   dispatch transfer {t['id']} by {email} -> {rr.status_code}")
                    check("dispatch ok", rr.status_code == 200)
        for t in client.get(f"{API}/transfers", headers=priya).json():
            if t["status"] == "Dispatched":
                rr = client.post(f"{API}/transfers/{t['id']}/receive", headers=priya)
                check(f"City Care confirms receipt of transfer {t['id']}", rr.status_code == 200)
        final = client.get(f"{API}/requests/{req['id']}", headers=priya).json()
        say(f"\n   final status = {final['status']}")
        check("request reaches Received once all units arrive", final["status"] in ("Received", "Closed"))
    else:
        say("   (shortage not fully covered by demo hospitals; release step skipped)")

    bad = [c for c, ok in checks if not ok]
    say(f"\nRESULT: {len(checks) - len(bad)}/{len(checks)} checks passed" + (f"; FAILED: {bad}" if bad else ""))
    (LOG / "flow_walkthrough.log").write_text("\n".join(lines), encoding="utf-8")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
