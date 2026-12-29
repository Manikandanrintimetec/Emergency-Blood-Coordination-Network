"""Diagnostic sweep: calls every API route as every kind of user and logs what it finds.

Run from the backend folder:  python -m diagnostics.sweep

It uses a throwaway SQLite database and never touches your real data. For every route, user
and a few bad inputs it records the status code. Any 5xx is logged together with the exact
file, line and source code inside `app/` where the error was raised.

Output:
  logs/diagnostics.log   readable log (one line per finding, full traceback for 5xx)
  logs/route_matrix.csv  route x user status codes, for reviewing who can call what
"""

from __future__ import annotations

import csv
import logging
import os
import sys
import tempfile
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
LOG_DIR = ROOT / "logs"
LOG_DIR.mkdir(exist_ok=True)

_tmp = Path(tempfile.mkdtemp(prefix="ebcn_sweep_"))
os.environ["DATABASE_URL"] = "sqlite:///" + (_tmp / "sweep.db").as_posix()
os.environ["JWT_SECRET"] = "sweep-secret"
os.environ["GROQ_API_KEY"] = ""
os.environ["AI_PROVIDER"] = "local"
os.environ["SMTP_HOST"] = ""

from fastapi.routing import APIRoute  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from starlette.requests import Request as StarletteRequest  # noqa: E402
from starlette.responses import JSONResponse  # noqa: E402

from app.db.base import Base  # noqa: E402
from app.db.session import SessionLocal, engine  # noqa: E402
from app.main import app as fastapi_app  # noqa: E402
from app.seed import _seed_hospitals_and_units, ensure_demo_users  # noqa: E402
from app import models as _models  # noqa: F401,E402

logging.basicConfig(
    filename=LOG_DIR / "diagnostics.log",
    filemode="w",
    level=logging.INFO,
    format="%(asctime)s %(levelname)-7s %(message)s",
)
log = logging.getLogger("sweep")
APP_DIR = str(ROOT / "app")
SERVER_ERRORS: dict[tuple[str, str], dict] = {}
CURRENT: dict[str, str] = {}


@fastapi_app.exception_handler(Exception)
async def _log_unhandled(request: StarletteRequest, exc: Exception):
    frames = [f for f in traceback.extract_tb(exc.__traceback__) if f.filename.startswith(APP_DIR)]
    where = frames[-1] if frames else None
    key = (where.filename, str(where.lineno)) if where else (type(exc).__name__, str(exc)[:80])
    entry = SERVER_ERRORS.setdefault(
        key,
        {
            "where": f"{Path(where.filename).relative_to(ROOT)}:{where.lineno} in {where.name}" if where else "?",
            "code": (where.line or "").strip() if where else "",
            "error": f"{type(exc).__name__}: {str(exc).splitlines()[0] if str(exc) else ''}",
            "calls": [],
            "trace": "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)),
        },
    )
    entry["calls"].append(f"{request.method} {request.url.path} as {CURRENT.get('actor')} ({CURRENT.get('variant')})")
    return JSONResponse({"detail": "Internal Server Error"}, status_code=500)


def setup_database() -> dict[str, str]:
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    hospitals = _seed_hospitals_and_units(db)
    created = ensure_demo_users(db, hospitals)
    db.commit()
    db.close()
    return {email: password for email, _role, password in created}


ACTORS = {
    "platform_admin": "admin@ebcn.test",
    "blood_bank_officer": "priya@citycare.test",
    "medical_officer": "rao@citycare.test",
    "hospital_admin": "admin@citycare.test",
    "officer_harbor": "officer@harbor.test",
    "donor": "donor.ab@ebcn.test",
    "lab_technician": "lab@citycare.test",
}


def main() -> int:
    passwords = setup_database()
    client = TestClient(fastapi_app, raise_server_exceptions=False)
    headers: dict[str, dict] = {"anonymous": {}}
    for actor, email in ACTORS.items():
        r = client.post("/api/v1/auth/login", json={"email": email, "password": passwords[email]})
        assert r.status_code == 200, f"login failed for {actor}: {r.text}"
        headers[actor] = {"Authorization": f"Bearer {r.json()['token']}"}
    log.info("Logged in as %d actors: %s", len(ACTORS), ", ".join(ACTORS))

    routes = [r for r in fastapi_app.routes if isinstance(r, APIRoute)]
    log.info("Sweeping %d routes", len(routes))
    rows: list[list] = []
    anon_open: list[str] = []
    total = 0

    for route in routes:
        for method in sorted(route.methods - {"HEAD", "OPTIONS"}):
            for variant, param in (("id=1", "1"), ("id=999999", "999999")):
                path = route.path
                for p in route.param_convertors if hasattr(route, "param_convertors") else {}:
                    path = path.replace("{" + p + "}", param if p.endswith("id") else "x")
                bodies = [None] if method == "GET" else [{}, {"x": 1}]
                for bi, body in enumerate(bodies):
                    row = [method, route.path, f"{variant}/body{bi}"]
                    for actor, hdr in headers.items():
                        CURRENT.update(actor=actor, variant=f"{variant}, body={body}")
                        resp = client.request(method, path, headers=hdr, json=body)
                        total += 1
                        row.append(resp.status_code)
                        if resp.status_code >= 500:
                            log.error("5xx %s %s as %s -> %s", method, path, actor, resp.status_code)
                        if actor == "anonymous" and resp.status_code < 300:
                            anon_open.append(f"{method} {route.path}")
                    rows.append(row)

    with open(LOG_DIR / "route_matrix.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["method", "route", "case", *headers.keys()])
        w.writerows(rows)

    log.info("Made %d calls", total)
    for route in sorted(set(anon_open)):
        log.warning("Open to anonymous users (2xx without login): %s", route)
    for err in SERVER_ERRORS.values():
        log.error(
            "\nSERVER ERROR at %s\n  code : %s\n  error: %s\n  first calls: %s\n%s",
            err["where"], err["code"], err["error"], "; ".join(err["calls"][:3]), err["trace"],
        )
    print(f"Calls made     : {total}")
    print(f"Distinct 5xx   : {len(SERVER_ERRORS)}")
    for err in SERVER_ERRORS.values():
        print(f"  {err['where']}\n    {err['code']}\n    {err['error']}\n    e.g. {err['calls'][0]}")
    print(f"Open to anon   : {len(set(anon_open))} route(s)")
    for route in sorted(set(anon_open)):
        print(f"  {route}")
    print(f"Log written to : {LOG_DIR / 'diagnostics.log'}")
    return 1 if SERVER_ERRORS else 0


if __name__ == "__main__":
    raise SystemExit(main())
