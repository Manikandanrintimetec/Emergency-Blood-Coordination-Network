"""Regression checks for reopened shortages, donor outreach limits and invalid-state actions."""

from datetime import date, timedelta

from app.core.enums import RoleName
from app.jobs import reservation_expiry, stock_freshness
from app.jobs.request_expiry import expire_overdue_requests
from app.jobs.unit_expiry import expire_overdue_units
from app.models import (
    AuditLog,
    BloodUnit,
    DonorScreening,
    Hospital,
    NetworkConfig,
    Notification,
    Offer,
    Request,
    Reservation,
)
from app.rules.donor_rules import deferral_reason
from app.services.config_service import radius_ladder
from app.services.donor_outreach_service import pipeline_count
from tests.test_document_scenarios import (
    accept,
    add_donor,
    add_hospital,
    add_unit,
    add_user,
    get_request,
    new_request,
    now,
    open_offer,
    public_request,
    staff,
)
from tests.test_donor_flow_fixes import _alerts, _book, _city, _donor_headers, _harbor, _planned

API = "/api/v1"
PASSING = {"grouping_ok": True, "infection_screen_ok": True}


def _use_session(monkeypatch, module, db):
    monkeypatch.setattr(module, "SessionLocal", lambda: db)
    monkeypatch.setattr(db, "close", lambda: None)


def _expire_holds(monkeypatch, db):
    db.query(Reservation).update({"hold_expires_at": now() - timedelta(minutes=1)})
    db.commit()
    _use_session(monkeypatch, reservation_expiry, db)
    reservation_expiry.run_reservation_expiry()


def _collect(client, db, priya, alert, code):
    headers, appointment_id = _book(client, db, alert, _city(db).id)
    rao = staff(client, "rao@citycare.test")
    base = f"{API}/donations/appointments/{appointment_id}"
    assert client.post(f"{base}/check-in", headers=priya).status_code == 200
    screening = {"questionnaire_complete": True, "identity_verified": True, "haemoglobin_g_dl": 13.5, "decision": "eligible"}
    assert client.post(f"{base}/screening", headers=rao, json=screening).status_code == 200
    assert client.post(f"{base}/collect", headers=priya, json={"unit_code": code}).status_code == 200
    return headers, base, rao


def test_expired_hold_on_planned_request_hands_over_to_donors(client, db_session, monkeypatch):
    add_unit(db_session, _city(db_session), "CC-O1", "O-")
    for n in range(1, 4):
        add_donor(db_session, n, "O-")
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, group="O-", units=1, priority="normal", hours=120)
    _expire_holds(monkeypatch, db_session)
    after = get_request(client, priya, req["id"])
    assert after["status"] == "Donor outreach"
    assert after["remaining_shortage"] == 1
    assert len(_alerts(db_session, req["id"], "Invited")) == 3


def test_reopened_shortage_uses_new_own_stock_first(client, db_session, monkeypatch):
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, units=1)
    add_unit(db_session, _city(db_session), "CC-NEW")
    _expire_holds(monkeypatch, db_session)
    after = get_request(client, priya, req["id"])
    assert after["status"] == "Awaiting clinical release"
    assert [r["unit_code"] for r in after["reservations"] if r["status"] == "Active"] == ["CC-NEW"]


def test_expired_reserved_unit_hands_over_to_donors(client, db_session):
    unit = add_unit(db_session, _city(db_session), "CC-O1", "O-")
    add_donor(db_session, 1, "O-")
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, group="O-", units=1, priority="normal", hours=120)
    unit.expires_at = date.today() - timedelta(days=1)
    db_session.commit()
    expire_overdue_units(db_session)
    assert len(_alerts(db_session, req["id"], "Invited")) == 1


def test_suspension_hands_a_planned_request_to_donors(client, db_session):
    supplier = add_hospital(db_session, "Hospital B", 13.10, 80.22, units=1, group="O-", prefix="HOSB")
    add_donor(db_session, 1, "O-")
    add_user(db_session, "root@ebcn.test", RoleName.PLATFORM_ADMIN.value)
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, group="O-", units=1, priority="normal", hours=120)
    officer = staff(client, "officer@hospital-b.test")
    assert accept(client, officer, open_offer(client, officer, req["public_code"])["id"], ["HOSB-1"]).status_code == 200
    root = staff(client, "root@ebcn.test")
    client.patch(f"{API}/admin/hospitals/{supplier.id}/status", headers=root, json={"status": "suspended"})
    assert len(_alerts(db_session, req["id"], "Invited")) == 1


def test_crossmatch_failure_hands_a_planned_request_to_donors(client, db_session):
    add_unit(db_session, _city(db_session), "CC-O1", "O-")
    add_donor(db_session, 1, "O-")
    priya = staff(client, "priya@citycare.test")
    rao = staff(client, "rao@citycare.test")
    req = new_request(client, priya, group="O-", units=1, priority="normal", hours=120)
    assert client.post(f"{API}/requests/{req['id']}/clinical-release/approve", headers=rao).status_code == 200
    reservation_id = req["reservations"][0]["id"]
    failed = client.post(
        f"{API}/transfers/reservations/{reservation_id}/crossmatch-fail", headers=rao, json={"disposition": "available"}
    )
    assert failed.status_code == 200, failed.text
    assert failed.json()["remaining_shortage"] == 1
    assert len(_alerts(db_session, req["id"], "Invited")) == 1


def test_critical_request_without_stock_records_the_protocol_once(client, db_session, monkeypatch):
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, group="B-", units=1, priority="critical")
    assert "Hospital protocol" in req["notes"]
    add_unit(db_session, _city(db_session), "CC-B1", "B-")
    rao = staff(client, "rao@citycare.test")
    assert client.post(f"{API}/requests/{req['id']}/reservations", headers=rao, json={"unit_code": "CC-B1"}).status_code == 200
    _expire_holds(monkeypatch, db_session)
    assert get_request(client, priya, req["id"])["notes"].count("Hospital protocol") == 1


def test_late_acceptance_moves_on_to_the_next_hospital(client, db_session):
    add_hospital(db_session, "Hospital B", 13.10, 80.22, units=1, group="B+", prefix="HOSB")
    add_hospital(db_session, "Hospital F", 13.30, 80.21, units=1, group="B+", prefix="HF")
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, group="B+", units=2)
    offer = db_session.query(Offer).filter(Offer.request_id == req["id"]).one()
    offer.expires_at = now() - timedelta(minutes=1)
    db_session.commit()
    late = accept(client, staff(client, "officer@hospital-b.test"), offer.id, ["HOSB-1"])
    assert late.status_code == 400
    offers = {o["hospital_name"]: o["status"] for o in get_request(client, priya, req["id"])["offers"]}
    assert offers == {"Hospital B": "Expired", "Hospital F": "Open"}


def test_radius_ladder_never_passes_the_maximum():
    assert radius_ladder(NetworkConfig(radius_ladder_km="10,25,50,100", max_radius_km=100)) == [10, 25, 50, 100]
    assert radius_ladder(NetworkConfig(radius_ladder_km="10,25,50,100", max_radius_km=20)) == [10, 20]
    assert radius_ladder(NetworkConfig(radius_ladder_km="10,25,50,100", max_radius_km=25)) == [10, 25]
    assert radius_ladder(NetworkConfig(radius_ladder_km="10,25", max_radius_km=5)) == [5]
    assert radius_ladder(NetworkConfig(radius_ladder_km="5,10", max_radius_km=100)) == [5, 10]


def test_search_stops_at_the_configured_maximum_radius(client, db_session):
    add_hospital(db_session, "Hospital F", 13.30, 80.21, units=1, group="O+", prefix="HF")
    db_session.query(NetworkConfig).update({"max_radius_km": 20})
    db_session.commit()
    req = new_request(client, staff(client, "priya@citycare.test"), group="O+", units=1)
    assert req["offers"] == []
    assert req["current_radius_km"] == 20


def test_cancelling_closes_invitations_and_blocks_outreach(client, db_session):
    priya, req = _planned(client, db_session)
    alert = _alerts(db_session, req["id"])[0]
    assert client.post(f"{API}/requests/{req['id']}/cancel", headers=priya).status_code == 200
    assert _alerts(db_session, req["id"], "Invited") == []
    assert client.post(f"{API}/requests/{req['id']}/donor-outreach", headers=priya).status_code == 400
    alert.status = "Invited"
    db_session.commit()
    refused = client.post(
        f"{API}/donor-alerts/{alert.id}/accept",
        headers=_donor_headers(client, db_session, alert),
        json={"blood_centre_id": _city(db_session).id, "slot_at": (now() + timedelta(days=1)).isoformat()},
    )
    assert refused.status_code == 400


def test_expired_request_closes_invitations(client, db_session):
    _, req = _planned(client, db_session)
    db_session.get(Request, req["id"]).needed_by = now() - timedelta(minutes=1)
    db_session.commit()
    expire_overdue_requests(db_session)
    assert _alerts(db_session, req["id"], "Invited") == []


def test_cleared_donor_unit_leaves_the_pipeline(client, db_session):
    priya, req = _planned(client, db_session, donors=8, units=2)
    _, _, rao = _collect(client, db_session, priya, _alerts(db_session, req["id"])[0], "D-1")
    assert pipeline_count(db_session, req["id"]) == 1
    assert client.post(f"{API}/inventory/units/D-1/test-results", headers=priya, json=PASSING).status_code == 200
    assert client.post(f"{API}/inventory/units/D-1/test-clearance", headers=rao, json={}).status_code == 200
    assert get_request(client, priya, req["id"])["remaining_shortage"] == 1
    assert pipeline_count(db_session, req["id"]) == 0


def test_donation_steps_refuse_invalid_states(client, db_session):
    priya, req = _planned(client, db_session)
    alert = _alerts(db_session, req["id"])[0]
    headers, base, _ = _collect(client, db_session, priya, alert, "D-1")
    assert client.post(f"{base}/collect", headers=priya, json={"unit_code": "D-2"}).status_code == 400
    failed = {"grouping_ok": False, "infection_screen_ok": True}
    assert client.post(f"{API}/inventory/units/CC-1/test-results", headers=priya, json=failed).status_code == 400
    assert db_session.query(BloodUnit).filter(BloodUnit.unit_code == "CC-1").one().status == "Available"
    assert client.post(f"{API}/donor-alerts/{alert.id}/decline", headers=headers).status_code == 400


def test_deferred_donor_is_not_invited_again(client, db_session):
    priya, req = _planned(client, db_session, donors=1)
    headers, appointment_id = _book(client, db_session, _alerts(db_session, req["id"])[0], _city(db_session).id)
    base = f"{API}/donations/appointments/{appointment_id}"
    assert client.post(f"{base}/check-in", headers=priya).status_code == 200
    rao = staff(client, "rao@citycare.test")
    deferral = {"questionnaire_complete": True, "identity_verified": True, "haemoglobin_g_dl": 10, "decision": "temporary_deferral"}
    assert client.post(f"{base}/screening", headers=rao, json=deferral).status_code == 200
    assert client.get(f"{API}/donors/me/eligibility", headers=headers).json()["eligible_for_invite"] is False
    second = new_request(client, priya, group="O-", units=1, priority="normal", hours=120)
    assert _alerts(db_session, second["id"]) == []
    db_session.query(DonorScreening).update({"created_at": now() - timedelta(days=91)})
    db_session.commit()
    assert client.get(f"{API}/donors/me/eligibility", headers=headers).json()["eligible_for_invite"] is True


def test_permanent_deferral_never_ends():
    assert deferral_reason("permanent_deferral", now() - timedelta(days=3650), 90)
    assert deferral_reason("eligible", now(), 90) is None


def test_temporary_deferral_length_comes_from_config(client, db_session):
    priya, req = _planned(client, db_session, donors=1)
    headers, appointment_id = _book(client, db_session, _alerts(db_session, req["id"])[0], _city(db_session).id)
    base = f"{API}/donations/appointments/{appointment_id}"
    client.post(f"{base}/check-in", headers=priya)
    rao = staff(client, "rao@citycare.test")
    client.post(f"{base}/screening", headers=rao, json={"questionnaire_complete": True, "identity_verified": True, "haemoglobin_g_dl": 10, "decision": "temporary_deferral"})
    db_session.query(DonorScreening).update({"created_at": now() - timedelta(days=20)})
    db_session.commit()
    assert client.get(f"{API}/donors/me/eligibility", headers=headers).json()["eligible_for_invite"] is False
    add_user(db_session, "root@ebcn.test", RoleName.PLATFORM_ADMIN.value)
    root = staff(client, "root@ebcn.test")
    assert client.put(f"{API}/admin/config", headers=root, json={"temporary_deferral_days": 0}).status_code == 422
    saved = client.put(f"{API}/admin/config", headers=root, json={"temporary_deferral_days": 14})
    assert saved.json()["temporary_deferral_days"] == 14
    assert client.get(f"{API}/donors/me/eligibility", headers=headers).json()["eligible_for_invite"] is True


def test_filling_a_request_closes_open_invitations(client, db_session):
    priya, req = _planned(client, db_session, donors=8, units=2)
    _, _, rao = _collect(client, db_session, priya, _alerts(db_session, req["id"])[0], "D-1")
    client.post(f"{API}/inventory/units/D-1/test-results", headers=priya, json=PASSING)
    add_unit(db_session, _city(db_session), "CC-O1", "O-")
    assert client.post(f"{API}/requests/{req['id']}/reservations", headers=rao, json={"unit_code": "CC-O1"}).status_code == 200
    assert _alerts(db_session, req["id"], "Invited")
    cleared = client.post(f"{API}/inventory/units/D-1/test-clearance", headers=rao, json={})
    assert cleared.json()["reserved_for_request"] is True
    assert _alerts(db_session, req["id"], "Invited") == []


def test_clearance_only_targets_allowed_requests(client, db_session):
    priya, req = _planned(client, db_session)
    _, _, rao = _collect(client, db_session, priya, _alerts(db_session, req["id"])[0], "D-1")
    client.post(f"{API}/inventory/units/D-1/test-results", headers=priya, json=PASSING)
    url = f"{API}/inventory/units/D-1/test-clearance"
    other = new_request(client, staff(client, "officer@harbor.test"), group="O-", units=1)
    pending = public_request(client, _city(db_session).id, units=1, group="O-")
    assert client.post(url, headers=rao, json={"request_id": 9999}).status_code == 404
    assert client.post(url, headers=rao, json={"request_id": other["id"]}).status_code == 403
    assert client.post(url, headers=rao, json={"request_id": pending["request_id"]}).status_code == 400
    db_session.expire_all()
    assert db_session.query(BloodUnit).filter(BloodUnit.unit_code == "D-1").one().status == "Quarantined"
    own = new_request(client, priya, group="O-", units=1)
    assert client.post(url, headers=rao, json={"request_id": own["id"]}).json()["reserved_for_request"] is True
    assert get_request(client, priya, own["id"])["remaining_shortage"] == 0


def test_clearance_after_the_linked_request_closed_keeps_the_unit_in_stock(client, db_session):
    priya, req = _planned(client, db_session)
    _, _, rao = _collect(client, db_session, priya, _alerts(db_session, req["id"])[0], "D-1")
    client.post(f"{API}/inventory/units/D-1/test-results", headers=priya, json=PASSING)
    client.post(f"{API}/requests/{req['id']}/cancel", headers=priya)
    cleared = client.post(f"{API}/inventory/units/D-1/test-clearance", headers=rao, json={}).json()
    assert cleared["status"] == "Available" and cleared["reserved_for_request"] is False


def test_only_a_pending_family_request_can_be_rejected(client, db_session):
    priya = staff(client, "priya@citycare.test")
    active = new_request(client, priya, units=2)
    body = {"reason": "Ward has no such patient"}
    assert client.post(f"{API}/public-requests/{active['id']}/reject", headers=priya, json=body).status_code == 400
    created = public_request(client, _city(db_session).id)
    assert client.post(f"{API}/public-requests/{created['request_id']}/reject", headers=priya, json=body).status_code == 200
    assert db_session.query(AuditLog).filter(AuditLog.action == "public_request.reject").count() == 1


def test_reserving_a_unit_needs_an_open_request(client, db_session):
    priya = staff(client, "priya@citycare.test")
    rao = staff(client, "rao@citycare.test")
    req = new_request(client, priya, units=2)
    add_unit(db_session, _city(db_session), "CC-2")
    add_unit(db_session, _city(db_session), "CC-OLD", days=-1)
    url = f"{API}/requests/{req['id']}/reservations"
    assert client.post(url, headers=rao, json={"unit_code": "CC-OLD"}).status_code == 400
    assert client.post(url, headers=rao, json={"unit_code": "CC-2"}).status_code == 200
    after = get_request(client, priya, req["id"])
    assert after["status"] == "Awaiting clinical release"
    assert not [o for o in after["offers"] if o["status"] == "Open"]
    assert client.post(f"{API}/requests/{req['id']}/cancel", headers=priya).status_code == 200
    assert client.post(url, headers=rao, json={"unit_code": "CC-2"}).status_code == 400


def test_release_once_and_return_to_the_current_source(client, db_session):
    priya = staff(client, "priya@citycare.test")
    rao = staff(client, "rao@citycare.test")
    harbor = staff(client, "officer@harbor.test")
    req = new_request(client, priya, units=2)
    unit = db_session.query(BloodUnit).filter(BloodUnit.unit_code == "HB-1").one()
    db_session.add(
        Reservation(
            request_id=req["id"],
            unit_id=unit.id,
            hospital_id=_city(db_session).id,
            status="Released",
            hold_expires_at=now(),
        )
    )
    db_session.commit()
    assert accept(client, harbor, open_offer(client, harbor, req["public_code"])["id"], ["HB-1"]).status_code == 200
    release = f"{API}/requests/{req['id']}/clinical-release/approve"
    assert client.post(release, headers=rao).status_code == 200
    assert client.post(release, headers=rao).status_code == 400
    transfer = client.get(f"{API}/transfers", headers=harbor).json()[0]
    assert client.post(f"{API}/transfers/{transfer['id']}/dispatch", headers=harbor).status_code == 200
    assert client.post(f"{API}/transfers/{transfer['id']}/receive", headers=priya).status_code == 200
    assert client.post(f"{API}/inventory/units/HB-1/mark-returned", headers=priya).status_code == 200
    db_session.expire_all()
    assert db_session.get(BloodUnit, unit.id).hospital_id == _harbor(db_session).id


def test_freshness_warning_is_sent_once_per_stale_period(client, db_session, monkeypatch):
    city = _city(db_session)
    city.stock_confirmed_at = now() - timedelta(hours=20)
    db_session.commit()
    _use_session(monkeypatch, stock_freshness, db_session)
    assert stock_freshness.run_stock_freshness_warnings() == 1
    assert stock_freshness.run_stock_freshness_warnings() == 0
    db_session.query(Notification).update({"created_at": now() - timedelta(hours=30)})
    db_session.commit()
    assert stock_freshness.run_stock_freshness_warnings() == 1
    db_session.query(Hospital).filter(Hospital.id == city.id).update({"stock_confirmed_at": None})
    db_session.commit()
    assert stock_freshness.run_stock_freshness_warnings() == 0
