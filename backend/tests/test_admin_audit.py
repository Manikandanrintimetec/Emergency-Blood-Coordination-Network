"""Staff management and the audit trail for admin and expiry actions."""

import json
from datetime import date, timedelta

from app.core.enums import RoleName
from app.jobs.donor_invites import run_donor_invite_maintenance
from app.jobs.request_expiry import expire_overdue_requests
from app.jobs.unit_expiry import expire_overdue_units
from app.models import AuditLog, BloodUnit, Offer, Request, User
from app.services.escalation_service import expire_due_offers
from tests.conftest import password_for
from tests.test_admin import NEW_HOSPITAL, hospital_admin_headers, platform_headers
from tests.test_document_scenarios import API, accept, add_hospital, add_user, new_request, now, open_offer, staff
from tests.test_donor_flow_fixes import _alerts, _city, _donor_headers, _harbor, _planned
from tests.test_flow_safety import _expire_holds

PASSWORD = "Staff-pass-2026"


def _new_staff(email="first@southgate.test", roles=("hospital_admin",)):
    return {"email": email, "full_name": "First Admin", "password": PASSWORD, "roles": list(roles)}


def _user(db, email):
    db.expire_all()
    return db.query(User).filter(User.email == email).one()


def _audit(db, action):
    db.expire_all()
    return db.query(AuditLog).filter(AuditLog.action == action).order_by(AuditLog.id).all()


def _visible(client, headers):
    return {row["action"]: row for row in client.get(f"{API}/audit-logs", headers=headers).json()}


def test_platform_admin_creates_first_admin_for_a_new_hospital(client, db_session):
    root = platform_headers(client, db_session)
    hospital = client.post(f"{API}/admin/hospitals", json=NEW_HOSPITAL, headers=root).json()
    url = f"{API}/admin/hospitals/{hospital['id']}/staff"
    assert client.get(url, headers=root).json() == []

    created = client.post(url, json=_new_staff(), headers=root)
    assert created.status_code == 200
    assert created.json()["hospital_id"] == hospital["id"]
    assert [s["email"] for s in client.get(url, headers=root).json()] == ["first@southgate.test"]

    signed_in = client.post(f"{API}/auth/login", json={"email": "first@southgate.test", "password": PASSWORD}).json()
    assert signed_in["hospital_id"] == hospital["id"]
    assert signed_in["roles"] == ["hospital_admin"]
    first = {"Authorization": f"Bearer {signed_in['token']}"}
    assert client.get(f"{API}/hospitals/me", headers=first).json()["name"] == NEW_HOSPITAL["name"]
    assert _visible(client, first)["staff.create"]["actor_name"] == "Platform admin"


def test_hospital_staff_routes_are_platform_only_and_reject_bad_input(client, db_session):
    root = platform_headers(client, db_session)
    admin = hospital_admin_headers(client, db_session)
    url = f"{API}/admin/hospitals/{_harbor(db_session).id}/staff"
    assert client.get(url, headers=admin).status_code == 403
    assert client.post(url, json=_new_staff(), headers=admin).status_code == 403
    assert client.post(url, json=_new_staff(roles=("platform_admin",)), headers=root).status_code == 403
    assert client.post(url, json=_new_staff(email="not-an-email"), headers=root).status_code == 422
    assert client.post(f"{API}/admin/hospitals/9999/staff", json=_new_staff(), headers=root).status_code == 404
    assert client.get(f"{API}/admin/hospitals/9999/staff", headers=root).status_code == 404


def test_hospital_admin_lists_only_own_staff(client, db_session):
    admin = hospital_admin_headers(client, db_session)
    rows = client.get(f"{API}/hospitals/me/staff", headers=admin).json()
    emails = {row["email"] for row in rows}
    assert {"admin@citycare.test", "priya@citycare.test"} <= emails
    assert "officer@harbor.test" not in emails
    assert all("hashed_password" not in row for row in rows)
    assert client.get(f"{API}/hospitals/me/staff", headers=staff(client, "priya@citycare.test")).status_code == 403


def test_hospital_admin_edits_roles_and_the_change_is_audited(client, db_session):
    admin = hospital_admin_headers(client, db_session)
    priya = _user(db_session, "priya@citycare.test")
    url = f"{API}/hospitals/me/staff/{priya.id}"
    response = client.patch(url, json={"roles": ["blood_bank_officer", "medical_officer"]}, headers=admin)
    assert response.status_code == 200
    assert response.json()["roles"] == ["blood_bank_officer", "medical_officer"]
    response = client.patch(url, json={"roles": ["medical_officer"]}, headers=admin)
    assert response.json()["roles"] == ["medical_officer"]

    meta = json.loads(_audit(db_session, "staff.update")[-1].meta_json)
    assert meta["roles"] == {"from": ["blood_bank_officer", "medical_officer"], "to": ["medical_officer"]}


def test_staff_edits_reject_forbidden_roles_other_hospitals_and_empty_changes(client, db_session):
    admin = hospital_admin_headers(client, db_session)
    url = f"{API}/hospitals/me/staff/{_user(db_session, 'priya@citycare.test').id}"
    assert client.patch(url, json={"roles": ["platform_admin"]}, headers=admin).status_code == 403
    assert client.patch(url, json={"roles": ["donor"]}, headers=admin).status_code == 403
    assert client.patch(url, json={"roles": []}, headers=admin).status_code == 422
    assert client.patch(url, json={}, headers=admin).status_code == 400

    other = _user(db_session, "officer@harbor.test")
    assert client.patch(f"{API}/hospitals/me/staff/{other.id}", json={"is_active": False}, headers=admin).status_code == 404
    assert _user(db_session, "officer@harbor.test").is_active

    mixed = add_user(db_session, "mixed@citycare.test", RoleName.PLATFORM_ADMIN.value, _city(db_session).id)
    assert client.patch(f"{API}/hospitals/me/staff/{mixed.id}", json={"is_active": False}, headers=admin).status_code == 403


def test_deactivated_staff_cannot_sign_in_or_use_an_old_token(client, db_session):
    admin = hospital_admin_headers(client, db_session)
    priya_headers = staff(client, "priya@citycare.test")
    url = f"{API}/hospitals/me/staff/{_user(db_session, 'priya@citycare.test').id}"
    credentials = {"email": "priya@citycare.test", "password": password_for("priya@citycare.test")}

    assert client.patch(url, json={"is_active": False}, headers=admin).json()["is_active"] is False
    assert client.get(f"{API}/auth/me", headers=priya_headers).status_code == 401
    assert client.post(f"{API}/auth/login", json=credentials).status_code == 403
    assert len(_audit(db_session, "staff.deactivate")) == 1

    assert client.patch(url, json={"is_active": True}, headers=admin).json()["is_active"] is True
    assert client.post(f"{API}/auth/login", json=credentials).status_code == 200
    assert len(_audit(db_session, "staff.activate")) == 1


def test_hospital_admin_cannot_lock_themselves_out(client, db_session):
    admin = hospital_admin_headers(client, db_session)
    url = f"{API}/hospitals/me/staff/{_user(db_session, 'admin@citycare.test').id}"
    assert client.patch(url, json={"is_active": False}, headers=admin).status_code == 400
    assert client.patch(url, json={"roles": ["medical_officer"]}, headers=admin).status_code == 400
    assert client.patch(url, json={"roles": ["hospital_admin", "medical_officer"]}, headers=admin).status_code == 200


def test_platform_admin_can_deactivate_a_hospital_staff_member(client, db_session):
    root = platform_headers(client, db_session)
    priya = _user(db_session, "priya@citycare.test")
    url = f"{API}/admin/hospitals/{priya.hospital_id}/staff/{priya.id}"
    assert client.patch(url, json={"is_active": False}, headers=root).status_code == 200
    assert not _user(db_session, "priya@citycare.test").is_active


def test_duplicate_roles_on_staff_creation_are_stored_once(client, db_session):
    admin = hospital_admin_headers(client, db_session)
    body = _new_staff("dup@citycare.test", ("medical_officer", "medical_officer"))
    response = client.post(f"{API}/hospitals/me/staff", json=body, headers=admin)
    assert response.status_code == 200
    assert response.json()["roles"] == ["medical_officer"]


def test_hospital_status_and_config_changes_are_audited(client, db_session):
    root = platform_headers(client, db_session)
    harbor = _harbor(db_session)
    client.patch(f"{API}/admin/hospitals/{harbor.id}/status", json={"status": "suspended"}, headers=root)
    meta = json.loads(_audit(db_session, "hospital.status")[0].meta_json)
    assert (meta["from"], meta["to"]) == ("active", "suspended")

    client.put(f"{API}/admin/config", json={"top_n_default": 7, "timeout_urgent_minutes": None}, headers=root)
    assert json.loads(_audit(db_session, "config.update")[0].meta_json) == {"top_n_default": {"from": 3, "to": 7}}
    client.put(f"{API}/admin/config", json={"top_n_default": 7}, headers=root)
    assert len(_audit(db_session, "config.update")) == 1
    assert client.get(f"{API}/admin/config", headers=root).json()["timeout_urgent_minutes"] == 15


def test_expiry_jobs_are_audited_and_visible_to_the_affected_hospital(client, db_session, monkeypatch):
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, units=1)
    _expire_holds(monkeypatch, db_session)
    assert _visible(client, priya)["reservation.expire"]["actor_name"] == "System"

    unit = db_session.query(BloodUnit).filter(BloodUnit.hospital_id == _city(db_session).id).first()
    unit.expires_at = date.today() - timedelta(days=1)
    db_session.get(Request, req["id"]).needed_by = now() - timedelta(minutes=1)
    db_session.commit()
    expire_overdue_units(db_session)
    expire_overdue_requests(db_session)

    seen = _visible(client, priya)
    assert {"unit.expire", "request.expire"} <= set(seen)
    assert not {"unit.expire", "request.expire", "reservation.expire"} & set(
        _visible(client, staff(client, "officer@harbor.test"))
    )


def test_offer_expiry_is_audited_by_the_job_and_on_a_late_accept(client, db_session):
    add_hospital(db_session, "Hospital B", 13.10, 80.22, units=1, prefix="HOSB")
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, units=20)
    officer = staff(client, "officer@hospital-b.test")
    offer_id = open_offer(client, officer, req["public_code"])["id"]
    db_session.get(Offer, offer_id).expires_at = now() - timedelta(minutes=1)
    db_session.commit()
    assert accept(client, officer, offer_id, ["HOSB-1"]).status_code == 400
    assert [row.entity_id for row in _audit(db_session, "offer.expire")] == [str(offer_id)]

    for offer in db_session.query(Offer).filter(Offer.status == "Open"):
        offer.expires_at = now() - timedelta(minutes=1)
    db_session.commit()
    expired = expire_due_offers(db_session)
    assert expired >= 1
    assert len(_audit(db_session, "offer.expire")) == 1 + expired


def test_donor_decline_and_invite_expiry_reach_the_requesting_hospital(client, db_session):
    priya, req = _planned(client, db_session)
    first = _alerts(db_session, req["id"])[0]
    assert client.post(f"{API}/donor-alerts/{first.id}/decline", headers=_donor_headers(client, db_session, first)).status_code == 200
    for alert in _alerts(db_session, req["id"], "Invited"):
        alert.created_at = now() - timedelta(hours=25)
    db_session.commit()
    run_donor_invite_maintenance(db_session)

    seen = _visible(client, priya)
    assert seen["donor.alert.decline"]["actor_name"] == "Donor"
    assert seen["donor.alert.expire"]["actor_name"] == "System"
