"""Regression checks for the remaining planned-MVP holes: freshness, crossmatch, reject reason, deactivate."""

import json
from datetime import timedelta

from app.core.enums import RoleName
from app.models import AuditLog, BloodUnit, Hospital, Offer
from tests.test_document_scenarios import (
    API,
    accept,
    add_hospital,
    add_unit,
    add_user,
    get_request,
    new_request,
    now,
    open_offer,
    staff,
)


def _city(db):
    return db.query(Hospital).filter(Hospital.name == "City Care").one()


def _harbor(db):
    return db.query(Hospital).filter(Hospital.name == "Harbor").one()


def test_stale_own_stock_is_not_reserved_and_nearby_search_still_runs(client, db_session):
    city = _city(db_session)
    city.stock_confirmed_at = now() - timedelta(hours=80)
    db_session.commit()
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, units=1)
    assert req["remaining_shortage"] == 1
    assert db_session.query(BloodUnit).filter(BloodUnit.unit_code == "CC-1").one().status == "Available"
    harbor = staff(client, "officer@harbor.test")
    offer = open_offer(client, harbor, req["public_code"])
    assert offer["status"] == "Open"


def test_fresh_own_stock_still_reserves_as_before(client, db_session):
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, units=1)
    assert req["remaining_shortage"] == 0
    assert db_session.query(BloodUnit).filter(BloodUnit.unit_code == "CC-1").one().status == "Reserved"


def test_manual_reserve_fails_while_hospital_stock_is_stale(client, db_session):
    priya = staff(client, "priya@citycare.test")
    rao = staff(client, "rao@citycare.test")
    req = new_request(client, priya, group="B-", units=1)
    add_unit(db_session, _city(db_session), "CC-B1", "B-")
    city = _city(db_session)
    city.stock_confirmed_at = now() - timedelta(hours=80)
    db_session.commit()
    stale = client.post(f"{API}/requests/{req['id']}/reservations", headers=rao, json={"unit_code": "CC-B1"})
    assert stale.status_code == 400, stale.text
    city.stock_confirmed_at = now()
    db_session.commit()
    fresh = client.post(f"{API}/requests/{req['id']}/reservations", headers=rao, json={"unit_code": "CC-B1"})
    assert fresh.status_code == 200, fresh.text


def test_offer_accept_fails_while_offering_hospital_stock_is_stale(client, db_session):
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, units=2)
    harbor = staff(client, "officer@harbor.test")
    offer = open_offer(client, harbor, req["public_code"])
    hospital = _harbor(db_session)
    hospital.stock_confirmed_at = now() - timedelta(hours=80)
    db_session.commit()
    stale = accept(client, harbor, offer["id"], ["HB-1"])
    assert stale.status_code == 400, stale.text
    assert db_session.query(BloodUnit).filter(BloodUnit.unit_code == "HB-1").one().status == "Available"
    hospital.stock_confirmed_at = now()
    db_session.commit()
    fresh = accept(client, harbor, offer["id"], ["HB-1"])
    assert fresh.status_code == 200, fresh.text


def test_receiving_blood_bank_officer_can_record_crossmatch_fail(client, db_session):
    add_hospital(db_session, "Hospital B", 13.10, 80.22, units=1, prefix="HOSB")
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, units=2, priority="critical")
    sender = staff(client, "officer@hospital-b.test")
    assert accept(client, sender, open_offer(client, sender, req["public_code"])["id"], ["HOSB-1"]).status_code == 200
    rao = staff(client, "rao@citycare.test")
    assert client.post(f"{API}/requests/{req['id']}/clinical-release/approve", headers=rao).status_code == 200
    transfer = client.get(f"{API}/transfers", headers=sender).json()[0]
    assert client.post(f"{API}/transfers/{transfer['id']}/dispatch", headers=sender).status_code == 200
    assert client.post(f"{API}/transfers/{transfer['id']}/receive", headers=priya).status_code == 200
    reservation_id = get_request(client, priya, req["id"])["reservations"][-1]["id"]
    failed = client.post(
        f"{API}/transfers/reservations/{reservation_id}/crossmatch-fail",
        headers=priya,
        json={"disposition": "quarantined"},
    )
    assert failed.status_code == 200, failed.text
    assert failed.json()["remaining_shortage"] == 1


def test_offer_reject_stores_the_typed_reason(client, db_session):
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, units=2)
    harbor = staff(client, "officer@harbor.test")
    offer = open_offer(client, harbor, req["public_code"])
    reason = "Units reserved for surgery"
    rejected = client.post(f"{API}/offers/{offer['id']}/reject", headers=harbor, json={"reason": reason})
    assert rejected.status_code == 200, rejected.text
    assert rejected.json()["reject_reason"] == reason
    stored = db_session.get(Offer, offer["id"])
    assert stored is not None and stored.reject_reason == reason
    log = db_session.query(AuditLog).filter(AuditLog.action == "offer.reject", AuditLog.entity_id == str(offer["id"])).one()
    assert json.loads(log.meta_json)["reason"] == reason


def test_offer_reject_refuses_a_blank_or_one_character_reason(client, db_session):
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, units=2)
    harbor = staff(client, "officer@harbor.test")
    offer = open_offer(client, harbor, req["public_code"])
    assert client.post(f"{API}/offers/{offer['id']}/reject", headers=harbor, json={"reason": ""}).status_code == 422
    assert client.post(f"{API}/offers/{offer['id']}/reject", headers=harbor, json={"reason": "x"}).status_code == 422
    omitted = client.post(f"{API}/offers/{offer['id']}/reject", headers=harbor, json={})
    assert omitted.status_code == 200, omitted.text
    assert omitted.json()["reject_reason"] == "No matching stock"


def test_platform_admin_can_deactivate_a_hospital_and_release_holds(client, db_session):
    b = add_hospital(db_session, "Hospital B", 13.10, 80.22, units=1, prefix="HOSB")
    add_hospital(db_session, "Hospital C", 13.06, 80.25, units=1, prefix="HC")
    add_user(db_session, "root@ebcn.test", RoleName.PLATFORM_ADMIN.value)
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, units=2, priority="critical")
    officer_b = staff(client, "officer@hospital-b.test")
    assert accept(client, officer_b, open_offer(client, officer_b, req["public_code"])["id"], ["HOSB-1"]).status_code == 200
    root = staff(client, "root@ebcn.test")
    deactivated = client.patch(f"{API}/admin/hospitals/{b.id}/status", headers=root, json={"status": "deactivated"})
    assert deactivated.status_code == 200, deactivated.text
    assert deactivated.json()["status"] == "deactivated"
    assert db_session.query(BloodUnit).filter(BloodUnit.unit_code == "HOSB-1").one().status == "Available"
    after = get_request(client, priya, req["id"])
    assert after["remaining_shortage"] == 1
    later = new_request(client, priya, units=3, priority="critical")
    assert "Hospital B" not in {o["hospital_name"] for o in later["offers"]}
    restored = client.patch(f"{API}/admin/hospitals/{b.id}/status", headers=root, json={"status": "active"})
    assert restored.status_code == 200 and restored.json()["status"] == "active"
