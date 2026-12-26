"""Release gate, hospital ownership, role grants and input validation."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from app.core.enums import RoleName
from app.models import Appointment, AuditLog, BloodUnit, Hospital, User
from tests.test_document_scenarios import API, accept, add_hospital, add_user, new_request, now, open_offer, staff


def city(db):
    return db.query(Hospital).filter(Hospital.name == "City Care").one()


def unit_status(db, code):
    db.expire_all()
    return db.query(BloodUnit).filter(BloodUnit.unit_code == code).one().status


# --------------------------------------------------------------------------------------
# clinical release gate
# --------------------------------------------------------------------------------------
def test_transfer_cannot_be_dispatched_before_clinical_release(client, db_session):
    add_hospital(db_session, "Hospital B", 13.10, 80.22, units=1, prefix="HOSB")
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, units=2, priority="critical")
    b = staff(client, "officer@hospital-b.test")
    assert accept(client, b, open_offer(client, b, req["public_code"])["id"], ["HOSB-1"]).status_code == 200
    transfer = client.get(f"{API}/transfers", headers=b).json()[0]

    early = client.post(f"{API}/transfers/{transfer['id']}/dispatch", headers=b)
    assert early.status_code == 400
    assert "clinical release" in early.json()["detail"].lower()
    assert unit_status(db_session, "HOSB-1") == "Reserved"

    rao = staff(client, "rao@citycare.test")
    assert client.post(f"{API}/requests/{req['id']}/clinical-release/approve", headers=rao).status_code == 200
    assert client.post(f"{API}/transfers/{transfer['id']}/dispatch", headers=b).status_code == 200


# --------------------------------------------------------------------------------------
# cross-hospital reads
# --------------------------------------------------------------------------------------
def test_other_hospital_cannot_read_request_or_ai_summary(client, db_session):
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, units=1)
    harbor = staff(client, "officer@harbor.test")
    assert client.get(f"{API}/requests/{req['id']}", headers=harbor).status_code == 403
    assert client.get(f"{API}/ai/requests/{req['id']}/summary", headers=harbor).status_code == 403
    assert client.get(f"{API}/requests/{req['id']}", headers=priya).status_code == 200
    assert client.get(f"{API}/ai/requests/{req['id']}/summary", headers=priya).status_code == 200

    add_user(db_session, "root@ebcn.test", RoleName.PLATFORM_ADMIN.value)
    assert client.get(f"{API}/requests/{req['id']}", headers=staff(client, "root@ebcn.test")).status_code == 200


def test_audit_log_is_scoped_to_own_hospital(client, db_session):
    priya = staff(client, "priya@citycare.test")
    harbor = staff(client, "officer@harbor.test")
    new_request(client, priya, units=1)
    new_request(client, harbor, units=1)
    harbor_ids = {u.id for u in db_session.query(User).filter(User.hospital_id == staff_hospital(db_session, "officer@harbor.test"))}

    rows = client.get(f"{API}/audit-logs", headers=harbor).json()
    assert rows and {r["actor_id"] for r in rows} <= harbor_ids

    add_user(db_session, "root@ebcn.test", RoleName.PLATFORM_ADMIN.value)
    everything = client.get(f"{API}/audit-logs", headers=staff(client, "root@ebcn.test")).json()
    assert len(everything) == db_session.query(AuditLog).count()


def staff_hospital(db, email):
    return db.query(User).filter(User.email == email).one().hospital_id


# --------------------------------------------------------------------------------------
# donation lab ownership
# --------------------------------------------------------------------------------------
def test_donation_lab_actions_are_limited_to_own_centre(client, db_session):
    appointment = Appointment(donor_alert_id=0, blood_centre_id=city(db_session).id, slot_at=now(), status="Booked")
    db_session.add(appointment)
    db_session.commit()
    harbor = staff(client, "officer@harbor.test")
    base = f"{API}/donations/appointments/{appointment.id}"
    assert client.post(f"{base}/check-in", headers=harbor).status_code == 403
    assert client.post(f"{base}/no-show", headers=harbor).status_code == 403
    assert client.post(f"{base}/collect", headers=harbor, json={"unit_code": "X-1"}).status_code == 403
    add_user(db_session, "doc@harbor.test", RoleName.MEDICAL_OFFICER.value, staff_hospital(db_session, "officer@harbor.test"))
    screening = {"haemoglobin_g_dl": 13.5, "decision": "eligible"}
    assert client.post(f"{base}/screening", headers=staff(client, "doc@harbor.test"), json=screening).status_code == 403
    db_session.expire_all()
    assert db_session.get(Appointment, appointment.id).status == "Booked"


def test_other_hospital_cannot_test_or_clear_a_unit(client, db_session):
    before = unit_status(db_session, "HB-1")
    priya = staff(client, "priya@citycare.test")
    failed = {"grouping_ok": False, "infection_screen_ok": True}
    assert client.post(f"{API}/inventory/units/HB-1/test-results", headers=priya, json=failed).status_code == 403
    rao = staff(client, "rao@citycare.test")
    assert client.post(f"{API}/inventory/units/HB-1/test-clearance", headers=rao, json={}).status_code == 403
    assert unit_status(db_session, "HB-1") == before


# --------------------------------------------------------------------------------------
# role grants
# --------------------------------------------------------------------------------------
def new_staff(role, email):
    return {"email": email, "full_name": "New Staff", "password": "Staff-pass-2026", "roles": [role]}


def test_hospital_admin_cannot_grant_platform_admin(client, db_session):
    add_user(db_session, "boss@citycare.test", RoleName.HOSPITAL_ADMIN.value, city(db_session).id)
    boss = staff(client, "boss@citycare.test")
    url = f"{API}/hospitals/me/staff"
    assert client.post(url, headers=boss, json=new_staff("platform_admin", "a@citycare.test")).status_code == 403
    assert client.post(url, headers=boss, json=new_staff("donor", "b@citycare.test")).status_code == 403
    assert client.post(url, headers=boss, json=new_staff("superuser", "c@citycare.test")).status_code == 422
    assert db_session.query(User).filter(User.email.in_(["a@citycare.test", "b@citycare.test", "c@citycare.test"])).count() == 0
    assert client.post(url, headers=boss, json=new_staff("medical_officer", "d@citycare.test")).status_code == 200

    add_user(db_session, "root@ebcn.test", RoleName.PLATFORM_ADMIN.value)
    root = staff(client, "root@ebcn.test")
    assert client.post(url, headers=root, json=new_staff("platform_admin", "e@ebcn.test")).status_code == 200


# --------------------------------------------------------------------------------------
# input validation
# --------------------------------------------------------------------------------------
def request_body(**overrides):
    body = {
        "blood_group": "AB+",
        "component": "RED_CELLS",
        "units_required": 1,
        "priority": "urgent",
        "needed_by": (now() + timedelta(hours=4)).isoformat(),
    }
    return {**body, **overrides}


@pytest.mark.parametrize(
    "overrides",
    [
        {"blood_group": "Z+"},
        {"component": "BONE_MARROW"},
        {"priority": "whenever"},
        {"needed_by": (now() - timedelta(hours=1)).isoformat()},
        {"units_required": 0},
    ],
)
def test_request_rejects_invalid_values(client, db_session, overrides):
    priya = staff(client, "priya@citycare.test")
    assert client.post(f"{API}/requests", headers=priya, json=request_body(**overrides)).status_code == 422


@pytest.mark.parametrize("overrides", [{"blood_group": "Z+"}, {"needed_by": (now() - timedelta(days=1)).isoformat()}])
def test_public_request_rejects_invalid_values(client, db_session, overrides):
    body = request_body(hospital_id=city(db_session).id, contact_name="Family", contact_phone="9000000000", **overrides)
    assert client.post(f"{API}/public-requests", json=body).status_code == 422


def test_unit_rejects_unknown_group_and_past_expiry(client, db_session):
    priya = staff(client, "priya@citycare.test")
    unit = {"unit_code": "CC-NEW", "blood_group": "AB+", "component": "RED_CELLS", "expires_at": date.today().isoformat()}
    assert client.post(f"{API}/inventory/units", headers=priya, json={**unit, "blood_group": "Q-"}).status_code == 422
    past = (date.today() - timedelta(days=1)).isoformat()
    assert client.post(f"{API}/inventory/units", headers=priya, json={**unit, "expires_at": past}).status_code == 422
    assert client.post(f"{API}/inventory/units", headers=priya, json=unit).status_code == 200


def test_unit_status_must_be_a_known_status(client, db_session):
    priya = staff(client, "priya@citycare.test")
    assert client.patch(f"{API}/inventory/units/CC-1/status", headers=priya, params={"status": "Teleported"}).status_code == 422
    assert unit_status(db_session, "CC-1") == "Available"
    assert client.patch(f"{API}/inventory/units/CC-1/status", headers=priya, params={"status": "Quarantined"}).status_code == 200


def test_admin_rejects_unknown_hospital_status_and_non_positive_config(client, db_session):
    add_user(db_session, "root@ebcn.test", RoleName.PLATFORM_ADMIN.value)
    root = staff(client, "root@ebcn.test")
    harbor_id = staff_hospital(db_session, "officer@harbor.test")
    assert client.patch(f"{API}/admin/hospitals/{harbor_id}/status", headers=root, json={"status": "bogus"}).status_code == 422
    assert client.put(f"{API}/admin/config", headers=root, json={"top_n_default": -1}).status_code == 422
    assert client.put(f"{API}/admin/config", headers=root, json={"radius_ladder_km": []}).status_code == 422
    assert client.put(f"{API}/admin/config", headers=root, json={"radius_ladder_km": [10, 0]}).status_code == 422


def test_donor_registration_rejects_unknown_blood_group(client, db_session):
    body = {
        "email": "new.donor@ebcn.test",
        "password": "Donor-pass-2026",
        "full_name": "New Donor",
        "blood_group": "C+",
        "home_pincode": "600001",
        "age": 30,
        "weight_kg": 60,
        "consent": True,
    }
    assert client.post(f"{API}/donors/register", json=body).status_code == 422
