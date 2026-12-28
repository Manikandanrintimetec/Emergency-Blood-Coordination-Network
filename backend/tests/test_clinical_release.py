"""Clinical release statuses and the same-person audit warning."""

import json

from app.core.enums import RoleName
from app.models import AuditLog, Hospital, Request, User, UserRole
from tests.test_document_scenarios import API, accept, add_hospital, add_unit, get_request, new_request, open_offer, staff


def _release(client, headers, req):
    done = client.post(f"{API}/requests/{req['id']}/clinical-release/approve", headers=headers)
    assert done.status_code == 200, done.text
    return done.json()


def _city(db):
    return db.query(Hospital).filter(Hospital.name == "City Care").one()


def test_filled_request_awaits_release_then_is_released_for_dispatch(client, db_session):
    add_hospital(db_session, "Hospital B", 13.10, 80.22, units=1, prefix="HOSB")
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, units=2)
    sender = staff(client, "officer@hospital-b.test")
    assert accept(client, sender, open_offer(client, sender, req["public_code"])["id"], ["HOSB-1"]).status_code == 200
    assert get_request(client, priya, req["id"])["status"] == "Awaiting clinical release"
    assert db_session.get(Request, req["id"]).fully_allocated_at is not None

    transfer = client.get(f"{API}/transfers", headers=sender).json()[0]
    assert client.post(f"{API}/transfers/{transfer['id']}/dispatch", headers=sender).status_code == 400
    assert _release(client, staff(client, "rao@citycare.test"), req)["status"] == "Released for dispatch"
    assert client.post(f"{API}/transfers/{transfer['id']}/dispatch", headers=sender).status_code == 200


def test_request_awaiting_release_can_still_be_cancelled(client, db_session):
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, units=1)
    assert req["status"] == "Awaiting clinical release"
    assert client.post(f"{API}/requests/{req['id']}/cancel", headers=priya).status_code == 200


def test_releasing_a_request_you_created_is_flagged(client, db_session):
    priya_user = db_session.query(User).filter(User.email == "priya@citycare.test").one()
    db_session.add(UserRole(user_id=priya_user.id, role=RoleName.MEDICAL_OFFICER.value))
    db_session.commit()
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, units=1)
    done = _release(client, priya, req)
    assert done["same_person_accept_and_release"] is True
    assert done["same_person_reasons"] == ["created_request"]
    log = db_session.query(AuditLog).filter(AuditLog.action == "clinical_release.approve").one()
    assert json.loads(log.meta_json)["same_person_reasons"] == ["created_request"]


def test_releasing_a_unit_you_reserved_is_flagged(client, db_session):
    priya = staff(client, "priya@citycare.test")
    rao = staff(client, "rao@citycare.test")
    req = new_request(client, priya, group="B-", units=1)
    add_unit(db_session, _city(db_session), "CC-B1", "B-")
    reserved = client.post(f"{API}/requests/{req['id']}/reservations", headers=rao, json={"unit_code": "CC-B1"})
    assert reserved.status_code == 200, reserved.text
    assert _release(client, rao, req)["same_person_reasons"] == ["reserved_unit"]


def _clear(client, officer, doctor, code, body=None):
    tests = {"grouping_ok": True, "infection_screen_ok": True}
    assert client.post(f"{API}/inventory/units/{code}/test-results", headers=officer, json=tests).status_code == 200
    cleared = client.post(f"{API}/inventory/units/{code}/test-clearance", headers=doctor, json=body or {})
    assert cleared.status_code == 200, cleared.text


def test_releasing_a_unit_you_cleared_is_flagged(client, db_session):
    priya = staff(client, "priya@citycare.test")
    rao = staff(client, "rao@citycare.test")
    add_unit(db_session, _city(db_session), "CC-B1", "B-", status="Quarantined")
    _clear(client, priya, rao, "CC-B1")
    req = new_request(client, priya, group="B-", units=1)
    assert _release(client, rao, req)["same_person_reasons"] == ["cleared_unit"]


def test_clearing_and_reserving_for_the_request_records_both_steps(client, db_session):
    priya = staff(client, "priya@citycare.test")
    rao = staff(client, "rao@citycare.test")
    req = new_request(client, priya, group="B-", units=1)
    add_unit(db_session, _city(db_session), "CC-B1", "B-", status="Quarantined")
    _clear(client, priya, rao, "CC-B1", {"request_id": req["id"]})
    assert _release(client, rao, req)["same_person_reasons"] == ["reserved_unit", "cleared_unit"]


def test_clearing_an_unrelated_unit_is_not_flagged(client, db_session):
    priya = staff(client, "priya@citycare.test")
    rao = staff(client, "rao@citycare.test")
    add_unit(db_session, _city(db_session), "CC-B1", "B-", status="Quarantined")
    _clear(client, priya, rao, "CC-B1")
    req = new_request(client, priya, units=1)
    done = _release(client, rao, req)
    assert done["same_person_accept_and_release"] is False
    assert done["same_person_reasons"] == []
