"""Reservation cancellation, donor consent, check-in measurements and the details the screens show."""

from datetime import date, timedelta

from app.models import Appointment, AuditLog, BloodUnit, Donor, DonorAlert, NetworkConfig, Notification, Transfer
from app.rules.unit_status import manual_status_options
from app.services.config_service import get_or_create_config
from tests.test_document_scenarios import API, accept, add_hospital, add_unit, get_request, new_request, open_offer, staff
from tests.test_donor_flow_fixes import _alerts, _book, _city, _donor_headers, _planned
from tests.test_flow_safety import _collect

MEASURES = {"weight_kg": 64.5, "systolic_bp": 120, "diastolic_bp": 80, "pulse_bpm": 72, "temperature_c": 36.8}


def _cancel(client, headers, req, reservation_id):
    return client.post(f"{API}/requests/{req['id']}/reservations/{reservation_id}/cancel", headers=headers)


def test_cancelling_one_reservation_releases_the_unit_and_finds_a_replacement(client, db_session):
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, units=1)
    held = req["reservations"][0]
    add_unit(db_session, _city(db_session), "CC-SPARE")

    response = _cancel(client, priya, req, held["id"])
    assert response.status_code == 200
    states = {r["unit_code"]: r["status"] for r in response.json()["reservations"]}
    assert states == {held["unit_code"]: "Released", "CC-SPARE": "Active"}
    db_session.expire_all()
    assert db_session.query(BloodUnit).filter(BloodUnit.unit_code == held["unit_code"]).one().status == "Available"
    assert db_session.query(AuditLog).filter(AuditLog.action == "reservation.cancel").count() == 1
    assert _cancel(client, priya, req, held["id"]).status_code == 400


def test_cancelling_a_remote_reservation_fails_its_transfer_and_tells_the_supplier(client, db_session):
    supplier = add_hospital(db_session, "Hospital B", 13.10, 80.22, units=1, group="O-", prefix="HOSB")
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, group="O-", units=1)
    officer = staff(client, "officer@hospital-b.test")
    assert accept(client, officer, open_offer(client, officer, req["public_code"])["id"], ["HOSB-1"]).status_code == 200
    held = get_request(client, priya, req["id"])["reservations"][0]
    assert held["hospital_name"] == "Hospital B"

    after = _cancel(client, priya, req, held["id"]).json()
    assert after["remaining_shortage"] == 1
    assert after["status"] == "Searching"
    db_session.expire_all()
    assert db_session.query(Transfer).filter(Transfer.reservation_id == held["id"]).one().status == "Failed"
    notice = f"Reservation cancelled for {req['public_code']}"
    assert db_session.query(Notification).filter(Notification.hospital_id == supplier.id, Notification.title == notice).count() == 1


def test_reservation_cancel_checks_role_hospital_and_release(client, db_session):
    priya = staff(client, "priya@citycare.test")
    rao = staff(client, "rao@citycare.test")
    req = new_request(client, priya, units=1)
    other = new_request(client, priya, units=1)
    held_id = req["reservations"][0]["id"]
    assert _cancel(client, rao, req, held_id).status_code == 403
    assert _cancel(client, staff(client, "officer@harbor.test"), req, held_id).status_code == 403
    assert _cancel(client, priya, other, held_id).status_code == 404
    assert client.post(f"{API}/requests/{req['id']}/clinical-release/approve", headers=rao).status_code == 200
    assert _cancel(client, priya, req, held_id).status_code == 400


def test_request_detail_counts_invited_and_booked_donors(client, db_session):
    priya, req = _planned(client, db_session)
    assert get_request(client, priya, req["id"])["donors_invited"] == 3
    _book(client, db_session, _alerts(db_session, req["id"])[0], _city(db_session).id)
    detail = get_request(client, priya, req["id"])
    assert (detail["donors_booked"], detail["donors_invited"]) == (1, 0)


def test_inventory_lists_manual_status_options_and_freshness_limits(client, db_session):
    priya = staff(client, "priya@citycare.test")
    unit = next(u for u in client.get(f"{API}/inventory/units", headers=priya).json() if u["unit_code"] == "CC-1")
    assert unit["status_options"] == ["Unavailable", "Quarantined", "Discarded"]
    assert manual_status_options("Reserved", date.today()) == []
    assert "Available" not in manual_status_options("Unavailable", date.today() - timedelta(days=1))

    stale = add_unit(db_session, _city(db_session), "CC-OLD", days=-1, status="Unavailable")
    refused = client.patch(f"{API}/inventory/units/{stale.unit_code}/status", headers=priya, params={"status": "Available"})
    assert refused.status_code == 400

    get_or_create_config(db_session)
    db_session.query(NetworkConfig).update({"stale_stock_warning_hours": 6})
    db_session.commit()
    assert client.get(f"{API}/inventory/freshness", headers=priya).json()["warning_hours"] == 6


def test_withdrawing_consent_closes_invitations_and_appointments(client, db_session):
    _, req = _planned(client, db_session, units=2)
    first, second = _alerts(db_session, req["id"])[:2]
    booked, appointment_id = _book(client, db_session, first, _city(db_session).id)
    invited = _donor_headers(client, db_session, second)

    for headers in (booked, invited):
        assert client.put(f"{API}/donors/me/consent", headers=headers, json={"consent": False}).json() == {"consent": False}
        assert "Consent missing" in client.get(f"{API}/donors/me/eligibility", headers=headers).json()["reasons"]
    db_session.expire_all()
    assert db_session.get(Appointment, appointment_id).status == "Cancelled"
    assert db_session.get(DonorAlert, second.id).status == "Declined"
    assert db_session.query(AuditLog).filter(AuditLog.action == "donor.consent.withdraw").count() == 2

    assert client.put(f"{API}/donors/me/consent", headers=invited, json={"consent": True}).json() == {"consent": True}
    assert client.get(f"{API}/donors/me/eligibility", headers=invited).json()["eligible_for_invite"] is True
    assert client.put(f"{API}/donors/me/consent", headers=staff(client, "priya@citycare.test"), json={"consent": False}).status_code == 403


def test_last_donation_date_rules_and_history_hospital_name(client, db_session):
    priya, req = _planned(client, db_session)
    alert = _alerts(db_session, req["id"])[0]
    donor_headers = _donor_headers(client, db_session, alert)
    url = f"{API}/donors/me"
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    assert client.put(url, headers=donor_headers, json={"last_donation_date": tomorrow}).status_code == 400
    assert client.put(url, headers=donor_headers, json={"last_donation_date": None}).json()["last_donation_date"] is None
    client.put(url, headers=donor_headers, json={"last_donation_date": (date.today() - timedelta(days=200)).isoformat()})
    assert client.put(url, headers=donor_headers, json={"available": True}).json()["last_donation_date"] is not None

    _collect(client, db_session, priya, alert, "DN-1")
    assert client.get(f"{url}/donations", headers=donor_headers).json()[0]["hospital_name"] == "City Care"
    earlier = (date.today() - timedelta(days=200)).isoformat()
    assert client.put(url, headers=donor_headers, json={"last_donation_date": earlier}).status_code == 400
    assert client.put(url, headers=donor_headers, json={"last_donation_date": None}).status_code == 400
    db_session.expire_all()
    assert db_session.get(Donor, alert.donor_id).last_donation_date == date.today()


def test_check_in_stores_measurements_for_the_medical_officer(client, db_session):
    priya, req = _planned(client, db_session)
    _, appointment_id = _book(client, db_session, _alerts(db_session, req["id"])[0], _city(db_session).id)
    url = f"{API}/donations/appointments/{appointment_id}/check-in"
    assert client.post(url, headers=priya, json={**MEASURES, "pulse_bpm": 5}).status_code == 422
    assert client.post(url, headers=priya, json={**MEASURES, "systolic_bp": 70}).status_code == 422
    assert client.post(url, headers=priya, json=MEASURES).json()["measurements"] == MEASURES

    rao = staff(client, "rao@citycare.test")
    row = next(a for a in client.get(f"{API}/donations/appointments", headers=rao).json() if a["id"] == appointment_id)
    assert row["measurements"] == MEASURES


def test_eligible_screening_requires_a_complete_questionnaire(client, db_session):
    priya, req = _planned(client, db_session)
    _, appointment_id = _book(client, db_session, _alerts(db_session, req["id"])[0], _city(db_session).id)
    base = f"{API}/donations/appointments/{appointment_id}"
    assert client.post(f"{base}/check-in", headers=priya, json=MEASURES).status_code == 200
    rao = staff(client, "rao@citycare.test")
    body = {"questionnaire_complete": False, "identity_verified": True, "haemoglobin_g_dl": 13.5, "decision": "eligible"}
    assert client.post(f"{base}/screening", headers=rao, json=body).status_code == 400
    assert client.post(f"{base}/screening", headers=rao, json={**body, "questionnaire_complete": True}).status_code == 200
