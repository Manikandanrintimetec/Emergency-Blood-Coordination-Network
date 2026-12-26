from datetime import datetime, timedelta, timezone

from tests.conftest import login, password_for


def test_login(client):
    r = client.post(
        "/api/v1/auth/login",
        json={"email": "priya@citycare.test", "password": password_for("priya@citycare.test")},
    )
    assert r.status_code == 200
    assert "blood_bank_officer" in r.json()["roles"]


def test_login_rejects_another_users_password_and_the_old_shared_one(client):
    other = client.post(
        "/api/v1/auth/login",
        json={"email": "priya@citycare.test", "password": password_for("rao@citycare.test")},
    )
    assert other.status_code == 401
    old = client.post("/api/v1/auth/login", json={"email": "priya@citycare.test", "password": "Password123"})
    assert old.status_code == 401


def test_create_request_reserves_own_and_alerts(client):
    h = login(client, "priya@citycare.test")
    needed = (datetime.now(timezone.utc) + timedelta(hours=3)).isoformat()
    r = client.post(
        "/api/v1/requests",
        headers=h,
        json={
            "blood_group": "AB+",
            "component": "RED_CELLS",
            "units_required": 3,
            "priority": "critical",
            "needed_by": needed,
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["remaining_shortage"] == 2
    assert len(body["offers"]) >= 1


def test_accept_offer(client):
    h = login(client, "priya@citycare.test")
    needed = (datetime.now(timezone.utc) + timedelta(hours=3)).isoformat()
    req = client.post(
        "/api/v1/requests",
        headers=h,
        json={
            "blood_group": "AB+",
            "component": "RED_CELLS",
            "units_required": 3,
            "priority": "critical",
            "needed_by": needed,
        },
    ).json()
    harbor = login(client, "officer@harbor.test")
    inbox = client.get("/api/v1/offers/inbox", headers=harbor).json()
    open_offer = next(o for o in inbox if o["status"] == "Open")
    acc = client.post(
        f"/api/v1/offers/{open_offer['id']}/accept",
        headers=harbor,
        json={"unit_codes": ["HB-1"]},
    )
    assert acc.status_code == 200, acc.text
    detail = client.get(f"/api/v1/requests/{req['id']}", headers=h).json()
    assert detail["remaining_shortage"] == 1


def test_staff_issues_and_replaces_family_tracking_link(client):
    h = login(client, "priya@citycare.test")
    needed = (datetime.now(timezone.utc) + timedelta(hours=3)).isoformat()
    req = client.post(
        "/api/v1/requests",
        headers=h,
        json={
            "blood_group": "AB+",
            "component": "RED_CELLS",
            "units_required": 1,
            "priority": "critical",
            "needed_by": needed,
        },
    ).json()
    issued = client.post(f"/api/v1/requests/{req['id']}/tracking-link", headers=h)
    assert issued.status_code == 200, issued.text
    token = issued.json()["tracking_token"]
    assert client.get(f"/api/v1/track/{token}").status_code == 200
    assert client.post(f"/api/v1/requests/{req['id']}/tracking-link", headers=h).status_code == 409
    replaced = client.post(f"/api/v1/requests/{req['id']}/tracking-link/revoke", headers=h)
    assert replaced.status_code == 200, replaced.text
    assert client.get(f"/api/v1/track/{token}").status_code == 404
    assert client.get(f"/api/v1/track/{replaced.json()['tracking_token']}").status_code == 200


def test_family_reject_uses_typed_reason(client):
    hospitals = client.get("/api/v1/public/hospitals").json()
    needed = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
    created = client.post(
        "/api/v1/public-requests",
        json={
            "hospital_id": hospitals[0]["id"],
            "blood_group": "O+",
            "component": "RED_CELLS",
            "units_required": 1,
            "priority": "normal",
            "needed_by": needed,
            "contact_name": "Sunita",
            "notes": "Doctor note",
        },
    )
    assert created.status_code == 200, created.text
    h = login(client, "priya@citycare.test")
    short = client.post(
        f"/api/v1/public-requests/{created.json()['request_id']}/reject",
        headers=h,
        json={"reason": "no"},
    )
    assert short.status_code == 422
    rejected = client.post(
        f"/api/v1/public-requests/{created.json()['request_id']}/reject",
        headers=h,
        json={"reason": "Could not reach the ward"},
    )
    assert rejected.status_code == 200, rejected.text
    assert rejected.json()["status"] == "Rejected"


def test_same_unit_cannot_be_reserved_twice(client):
    h = login(client, "priya@citycare.test")
    needed = (datetime.now(timezone.utc) + timedelta(hours=3)).isoformat()
    first = client.post(
        "/api/v1/requests",
        headers=h,
        json={
            "blood_group": "AB+",
            "component": "RED_CELLS",
            "units_required": 2,
            "priority": "critical",
            "needed_by": needed,
        },
    ).json()
    second = client.post(
        "/api/v1/requests",
        headers=h,
        json={
            "blood_group": "AB+",
            "component": "RED_CELLS",
            "units_required": 2,
            "priority": "critical",
            "needed_by": needed,
        },
    ).json()
    harbor = login(client, "officer@harbor.test")
    inbox = client.get("/api/v1/offers/inbox", headers=harbor).json()
    offers = [o for o in inbox if o["status"] == "Open" and o["request_code"] in {first["public_code"], second["public_code"]}]
    assert len(offers) >= 2
    ok = client.post(f"/api/v1/offers/{offers[0]['id']}/accept", headers=harbor, json={"unit_codes": ["HB-1"]})
    assert ok.status_code == 200, ok.text
    again = client.post(f"/api/v1/offers/{offers[1]['id']}/accept", headers=harbor, json={"unit_codes": ["HB-1"]})
    assert again.status_code == 400


def test_donor_outreach_waits_for_hospital_search(client):
    h = login(client, "priya@citycare.test")
    needed = (datetime.now(timezone.utc) + timedelta(days=5)).isoformat()
    req = client.post(
        "/api/v1/requests",
        headers=h,
        json={
            "blood_group": "AB+",
            "component": "RED_CELLS",
            "units_required": 3,
            "priority": "normal",
            "needed_by": needed,
        },
    ).json()
    blocked = client.post(f"/api/v1/requests/{req['id']}/donor-outreach", headers=h)
    assert blocked.status_code == 400
    assert "search" in blocked.json()["detail"].lower()
