from app.core.enums import RoleName
from app.core.security import hash_password
from app.models import Hospital, User, UserRole
from tests.conftest import login, password_for


def add_user(db, email, role, hospital_name=None):
    hospital_id = None
    if hospital_name:
        hospital_id = db.query(Hospital).filter(Hospital.name == hospital_name).one().id
    user = User(
        email=email,
        full_name=email.split("@")[0],
        hashed_password=hash_password(password_for(email)),
        hospital_id=hospital_id,
    )
    db.add(user)
    db.flush()
    db.add(UserRole(user_id=user.id, role=role))
    db.commit()
    return user


def platform_headers(client, db_session):
    add_user(db_session, "root@ebcn.test", RoleName.PLATFORM_ADMIN.value)
    return login(client, "root@ebcn.test")


def hospital_admin_headers(client, db_session):
    add_user(db_session, "admin@citycare.test", RoleName.HOSPITAL_ADMIN.value, "City Care")
    return login(client, "admin@citycare.test")


NEW_HOSPITAL = {
    "name": "Southgate Hospital",
    "licence_number": "LIC-SG-009",
    "address": "Adyar, Chennai",
    "latitude": 13.0,
    "longitude": 80.25,
}


def test_blood_bank_officer_cannot_read_or_change_network_config(client):
    headers = login(client, "priya@citycare.test")
    assert client.get("/api/v1/admin/config", headers=headers).status_code == 403
    assert client.put("/api/v1/admin/config", json={"top_n_default": 9}, headers=headers).status_code == 403


def test_platform_admin_updates_network_config(client, db_session):
    headers = platform_headers(client, db_session)
    r = client.put(
        "/api/v1/admin/config",
        json={"top_n_default": 7, "radius_ladder_km": [5, 10, 20]},
        headers=headers,
    )
    assert r.status_code == 200
    saved = client.get("/api/v1/admin/config", headers=headers).json()
    assert saved["top_n_default"] == 7
    assert saved["radius_ladder_km"] == "5,10,20"


def test_platform_admin_onboards_hospital_as_pending(client, db_session):
    headers = platform_headers(client, db_session)
    r = client.post("/api/v1/admin/hospitals", json=NEW_HOSPITAL, headers=headers)
    assert r.status_code == 200
    assert r.json()["status"] == "pending"
    assert client.post("/api/v1/admin/hospitals", json=NEW_HOSPITAL, headers=headers).status_code == 400


def test_only_platform_admin_can_onboard_hospitals(client):
    headers = login(client, "priya@citycare.test")
    assert client.post("/api/v1/admin/hospitals", json=NEW_HOSPITAL, headers=headers).status_code == 403


def test_platform_admin_can_suspend_and_activate_a_hospital(client, db_session):
    headers = platform_headers(client, db_session)
    harbor = db_session.query(Hospital).filter(Hospital.name == "Harbor").one()
    r = client.patch(f"/api/v1/admin/hospitals/{harbor.id}/status", json={"status": "suspended"}, headers=headers)
    assert r.status_code == 200 and r.json()["status"] == "suspended"
    r = client.patch(f"/api/v1/admin/hospitals/{harbor.id}/status", json={"status": "active"}, headers=headers)
    assert r.json()["status"] == "active"


def test_admin_summary_counts_hospitals(client, db_session):
    headers = platform_headers(client, db_session)
    body = client.get("/api/v1/admin/summary", headers=headers).json()
    assert body["hospitals_active"] == 2
    assert body["hospitals_pending"] == 0


def test_hospital_admin_adds_staff_who_can_sign_in_with_their_own_password(client, db_session):
    headers = hospital_admin_headers(client, db_session)
    r = client.post(
        "/api/v1/hospitals/me/staff",
        json={
            "email": "New.Staff@citycare.test",
            "full_name": "New Staff",
            "password": "Fresh-Pass-2026",
            "roles": [RoleName.BLOOD_BANK_OFFICER.value],
        },
        headers=headers,
    )
    assert r.status_code == 200
    assert r.json()["email"] == "new.staff@citycare.test"

    signed_in = client.post(
        "/api/v1/auth/login",
        json={"email": "new.staff@citycare.test", "password": "Fresh-Pass-2026"},
    )
    assert signed_in.status_code == 200
    assert signed_in.json()["roles"] == [RoleName.BLOOD_BANK_OFFICER.value]

    staff = db_session.query(User).filter(User.email == "new.staff@citycare.test").one()
    other = db_session.query(User).filter(User.email == "priya@citycare.test").one()
    assert staff.hashed_password != other.hashed_password


def test_staff_creation_rejects_a_weak_password(client, db_session):
    headers = hospital_admin_headers(client, db_session)
    r = client.post(
        "/api/v1/hospitals/me/staff",
        json={"email": "weak@citycare.test", "full_name": "Weak", "password": "short1", "roles": ["blood_bank_officer"]},
        headers=headers,
    )
    assert r.status_code == 422


def test_staff_creation_rejects_a_duplicate_email(client, db_session):
    headers = hospital_admin_headers(client, db_session)
    r = client.post(
        "/api/v1/hospitals/me/staff",
        json={
            "email": "priya@citycare.test",
            "full_name": "Copy",
            "password": "Fresh-Pass-2026",
            "roles": ["blood_bank_officer"],
        },
        headers=headers,
    )
    assert r.status_code == 400


def test_blood_bank_officer_cannot_add_staff(client):
    headers = login(client, "priya@citycare.test")
    r = client.post(
        "/api/v1/hospitals/me/staff",
        json={"email": "x@citycare.test", "full_name": "X", "password": "Fresh-Pass-2026", "roles": ["donor"]},
        headers=headers,
    )
    assert r.status_code == 403


def test_hospital_admin_updates_own_hospital_profile(client, db_session):
    headers = hospital_admin_headers(client, db_session)
    r = client.patch("/api/v1/hospitals/me", json={"address": "New Road, Chennai"}, headers=headers)
    assert r.status_code == 200
    assert r.json()["address"] == "New Road, Chennai"
