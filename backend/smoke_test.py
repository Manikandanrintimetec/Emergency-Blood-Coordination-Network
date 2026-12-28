"""Live smoke test against a running API.

Set the demo passwords from backend/demo_credentials.txt first, for example:
  $env:PRIYA_PASSWORD = "..."; $env:HARBOR_PASSWORD = "..."
"""

import datetime
import os

import httpx

base = "http://127.0.0.1:8000"
priya_password = os.environ["PRIYA_PASSWORD"]
harbor_password = os.environ["HARBOR_PASSWORD"]

r = httpx.post(f"{base}/api/v1/auth/login", json={"email": "priya@citycare.test", "password": priya_password})
print("login", r.status_code, r.text[:200])
r.raise_for_status()
token = r.json()["token"]
h = {"Authorization": f"Bearer {token}"}
needed = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=3)).isoformat()
req = httpx.post(
    f"{base}/api/v1/requests",
    headers=h,
    json={
        "blood_group": "AB+",
        "component": "RED_CELLS",
        "units_required": 4,
        "priority": "critical",
        "needed_by": needed,
        "notes": "demo",
    },
)
print("create", req.status_code, req.text[:500])
req.raise_for_status()
data = req.json()
print("code", data["public_code"], "shortage", data["remaining_shortage"], "offers", len(data["offers"]))
h2 = httpx.post(
    f"{base}/api/v1/auth/login", json={"email": "officer@harbor.test", "password": harbor_password}
).json()["token"]
hh = {"Authorization": f"Bearer {h2}"}
inbox = httpx.get(f"{base}/api/v1/offers/inbox", headers=hh).json()
open_offers = [o for o in inbox if o["status"] == "Open"]
print("open", [(o["id"], o.get("from_hospital")) for o in open_offers])
o = open_offers[0]
acc = httpx.post(
    f"{base}/api/v1/offers/{o['id']}/accept",
    headers=hh,
    json={"unit_codes": ["HB-2026-0088", "HB-2026-0089"]},
)
print("accept", acc.status_code, acc.text[:300])
detail = httpx.get(f"{base}/api/v1/requests/{data['id']}", headers=h).json()
print("after shortage", detail["remaining_shortage"])
print([(x["hospital_name"], x["status"], x["units_accepted"]) for x in detail["offers"]])
