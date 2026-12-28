"""Regression checks for returned units, passwords, screening checks and pledge appointments."""

from datetime import date, timedelta

from app.models import Appointment, AuditLog, BloodUnit, Donor, Hospital, Reservation, User
from app.services.metrics_service import success_measures
from tests.conftest import password_for
from tests.test_admin import hospital_admin_headers, platform_headers
from tests.test_ai_pledges_metrics import _planned, _pledge, _share
from tests.test_document_scenarios import API, get_request, new_request, now, staff


def _returned_own_unit(client):
    priya = staff(client, "priya@citycare.test")
    rao = staff(client, "rao@citycare.test")
    req = new_request(client, priya, units=1)
    assert client.post(f"{API}/requests/{req['id']}/clinical-release/approve", headers=rao).status_code == 200
    assert client.post(f"{API}/inventory/units/CC-1/mark-returned", headers=priya).status_code == 200
    return priya, rao, req


def _set_status(client, headers, code, status):
    return client.patch(f"{API}/inventory/units/{code}/status", headers=headers, params={"status": status})


def test_returned_unit_can_be_restocked_and_reused(client, db_session):
    priya, rao, req = _returned_own_unit(client)
    harbor = staff(client, "officer@harbor.test")
    assert _set_status(client, harbor, "CC-1", "Available").status_code == 404
    restocked = _set_status(client, priya, "CC-1", "Available")
    assert restocked.status_code == 200, restocked.text
    assert restocked.json()["status"] == "Available"

    again = new_request(client, priya, units=1)
    assert again["remaining_shortage"] == 0
    assert client.post(f"{API}/requests/{again['id']}/clinical-release/approve", headers=rao).status_code == 200

    old = get_request(client, priya, req["id"])
    assert old["status"] == "Closed" and old["remaining_shortage"] == 0
    reservation = old["reservations"][0]
    assert reservation["status"] == "Returned" and reservation["unit_status"] == "Returned"
    stale = client.post(f"{API}/transfers/reservations/{reservation['id']}/crossmatch-fail", headers=rao, json={})
    assert stale.status_code == 400
    assert success_measures(db_session)["double_reservations"] == 0


def test_expired_returned_unit_can_only_be_quarantined_or_discarded(client, db_session):
    priya, _rao, _req = _returned_own_unit(client)
    unit = db_session.query(BloodUnit).filter(BloodUnit.unit_code == "CC-1").one()
    unit.expires_at = date.today() - timedelta(days=1)
    db_session.commit()
    assert _set_status(client, priya, "CC-1", "Available").status_code == 400
    assert _set_status(client, priya, "CC-1", "Discarded").status_code == 200
    assert db_session.query(Reservation).one().status == "Returned"


def _login(client, email, password):
    return client.post(f"{API}/auth/login", json={"email": email, "password": password})


def test_changing_password_signs_out_old_sessions(client, db_session):
    email = "priya@citycare.test"
    old = staff(client, email)
    url = f"{API}/auth/change-password"
    current = password_for(email)
    new = "Fresh-password-42"
    assert client.post(url, headers=old, json={"current_password": "wrong", "new_password": new}).status_code == 400
    assert client.post(url, headers=old, json={"current_password": current, "new_password": "short"}).status_code == 422
    assert client.post(url, headers=old, json={"current_password": current, "new_password": current}).status_code == 400
    changed = client.post(url, headers=old, json={"current_password": current, "new_password": new})
    assert changed.status_code == 200, changed.text
    assert client.get(f"{API}/auth/me", headers=old).status_code == 401
    fresh = {"Authorization": f"Bearer {changed.json()['token']}"}
    assert client.get(f"{API}/auth/me", headers=fresh).status_code == 200
    assert _login(client, email, current).status_code == 401
    assert _login(client, email, new).status_code == 200
    assert db_session.query(AuditLog).filter(AuditLog.action == "account.password.change").count() == 1


def test_admins_can_reset_staff_passwords_within_their_scope(client, db_session):
    admin = hospital_admin_headers(client, db_session)
    priya_user = db_session.query(User).filter(User.email == "priya@citycare.test").one()
    harbor_user = db_session.query(User).filter(User.email == "officer@harbor.test").one()
    admin_user = db_session.query(User).filter(User.email == "admin@citycare.test").one()
    priya = staff(client, "priya@citycare.test")
    body = {"new_password": "Reset-password-42"}
    base = f"{API}/hospitals/me/staff"
    assert client.post(f"{base}/{priya_user.id}/reset-password", headers=priya, json=body).status_code == 403
    assert client.post(f"{base}/{harbor_user.id}/reset-password", headers=admin, json=body).status_code == 404
    assert client.post(f"{base}/{admin_user.id}/reset-password", headers=admin, json=body).status_code == 400
    assert client.post(f"{base}/{priya_user.id}/reset-password", headers=admin, json=body).status_code == 200
    assert client.get(f"{API}/auth/me", headers=priya).status_code == 401
    assert _login(client, "priya@citycare.test", body["new_password"]).status_code == 200

    root = platform_headers(client, db_session)
    url = f"{API}/admin/hospitals/{harbor_user.hospital_id}/staff/{harbor_user.id}/reset-password"
    assert client.post(url, headers=admin, json=body).status_code == 403
    assert client.post(url, headers=root, json=body).status_code == 200
    logs = db_session.query(AuditLog).filter(AuditLog.action == "staff.password.reset").all()
    assert len(logs) == 2 and all(body["new_password"] not in (log.meta_json or "") for log in logs)


def _booked_pledge(client):
    priya = staff(client, "priya@citycare.test")
    req = _planned(client, priya)
    pledge_id = _pledge(client, _share(client, priya, req)["share_token"])
    slot = (now() + timedelta(days=1)).isoformat()
    booked = client.patch(f"{API}/pledges/{pledge_id}", headers=priya, json={"status": "scheduled", "slot_at": slot})
    assert booked.status_code == 200, booked.text
    return priya, req, pledge_id, booked.json()["appointment_id"]


def test_screening_requires_questionnaire_and_identity_answers(client, db_session):
    priya, _req, _pledge_id, appointment_id = _booked_pledge(client)
    rao = staff(client, "rao@citycare.test")
    base = f"{API}/donations/appointments/{appointment_id}"
    assert client.post(f"{base}/check-in", headers=priya).status_code == 200
    body = {"haemoglobin_g_dl": 13.5, "decision": "eligible"}
    assert client.post(f"{base}/screening", headers=rao, json=body).status_code == 422
    partial = {**body, "questionnaire_complete": True}
    assert client.post(f"{base}/screening", headers=rao, json=partial).status_code == 422
    full = {**partial, "identity_verified": True}
    assert client.post(f"{base}/screening", headers=rao, json=full).status_code == 200


def test_pledge_appointment_can_be_rescheduled_while_booked(client, db_session):
    priya, req, pledge_id, appointment_id = _booked_pledge(client)
    harbor = db_session.query(Hospital).filter(Hospital.name == "Harbor").one()
    url = f"{API}/pledges/{pledge_id}/appointment"
    later = (now() + timedelta(days=2)).isoformat()
    other = staff(client, "officer@harbor.test")
    assert client.patch(url, headers=other, json={"slot_at": later}).status_code == 403
    too_late = (now() + timedelta(hours=121)).isoformat()
    assert client.patch(url, headers=priya, json={"slot_at": too_late}).status_code == 400
    moved = client.patch(url, headers=priya, json={"slot_at": later, "blood_centre_id": harbor.id})
    assert moved.status_code == 200, moved.text
    listed = client.get(f"{API}/requests/{req['id']}/pledges", headers=priya).json()[0]
    assert listed["blood_centre_id"] == harbor.id and listed["appointment_id"] == appointment_id
    assert client.post(f"{API}/donations/appointments/{appointment_id}/check-in", headers=other).status_code == 200
    assert client.patch(url, headers=priya, json={"slot_at": later}).status_code == 400
    assert client.post(f"{url}/cancel", headers=priya).status_code == 400


def test_cancelled_pledge_appointment_can_be_booked_again(client, db_session):
    priya, req, pledge_id, appointment_id = _booked_pledge(client)
    donors = db_session.query(Donor).count()
    cancelled = client.post(f"{API}/pledges/{pledge_id}/appointment/cancel", headers=priya)
    assert cancelled.status_code == 200 and cancelled.json()["status"] == "declined"
    db_session.expire_all()
    assert db_session.get(Appointment, appointment_id).status == "Cancelled"
    assert get_request(client, priya, req["id"])["donors_booked"] == 0
    assert client.get(f"{API}/requests/{req['id']}/pledges", headers=priya).json()[0]["can_rebook"] is True

    slot = (now() + timedelta(days=2)).isoformat()
    again = client.patch(f"{API}/pledges/{pledge_id}", headers=priya, json={"status": "scheduled", "slot_at": slot})
    assert again.status_code == 200, again.text
    assert again.json()["appointment_id"] != appointment_id
    assert db_session.query(Donor).count() == donors
    assert get_request(client, priya, req["id"])["donors_booked"] == 1
    assert success_measures(db_session)["invited_donors_cleared_rate"] is None
