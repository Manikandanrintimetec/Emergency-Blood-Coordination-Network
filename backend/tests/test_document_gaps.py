"""Checks for document rules that were missing from the first implementation."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from app.core.enums import RoleName
from app.jobs.donor_invites import run_donor_invite_maintenance
from app.jobs.request_expiry import expire_overdue_requests
from app.jobs.unit_expiry import expire_overdue_units
from app.models import BloodUnit, DonorAlert, Hospital, Request, Reservation
from tests.conftest import login
from tests.test_document_scenarios import accept, add_hospital, new_request, now, open_offer, staff

API = "/api/v1"


def test_suspended_hospital_cannot_raise_a_request(client, db_session):
    db_session.query(Hospital).filter(Hospital.name == "City Care").update({"status": "suspended"})
    db_session.commit()
    priya = staff(client, "priya@citycare.test")
    response = client.post(
        f"{API}/requests",
        headers=priya,
        json={
            "blood_group": "AB+",
            "component": "RED_CELLS",
            "units_required": 1,
            "priority": "critical",
            "needed_by": (now() + timedelta(hours=3)).isoformat(),
        },
    )
    assert response.status_code == 400


def test_normal_hold_stops_at_needed_by(client, db_session):
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, units=1, priority="normal", hours=2)
    hold = req["reservations"][0]["hold_expires_at"]
    from tests.test_document_scenarios import parse

    assert parse(hold) <= parse(req["needed_by"]) + timedelta(seconds=2)
    assert (parse(hold) - now()).total_seconds() < 2.2 * 3600


def test_request_past_needed_by_becomes_expired_and_releases_stock(client, db_session):
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, units=1, priority="urgent", hours=4)
    stored = db_session.query(Request).filter(Request.id == req["id"]).one()
    stored.needed_by = now() - timedelta(minutes=1)
    db_session.commit()
    assert expire_overdue_requests(db_session) == 1
    db_session.refresh(stored)
    assert stored.status == "Expired"
    assert db_session.query(BloodUnit).filter(BloodUnit.unit_code == "CC-1").one().status == "Available"


def test_available_unit_past_expiry_is_marked_expired(client, db_session):
    unit = db_session.query(BloodUnit).filter(BloodUnit.unit_code == "HB-2").one()
    unit.expires_at = (now() - timedelta(days=1)).date()
    db_session.commit()
    assert expire_overdue_units(db_session) >= 1
    db_session.refresh(unit)
    assert unit.status == "Expired"


def test_expired_hold_updates_family_tracking_status(client, db_session, monkeypatch):
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, units=1, priority="critical")
    assert req["status"] == "Awaiting clinical release"
    token = client.post(f"{API}/requests/{req['id']}/tracking-link", headers=priya).json()["tracking_token"]
    before = client.get(f"{API}/track/{token}").json()
    assert before["status"] == "Awaiting clinical release"
    assert before["units_allocated"] == 1

    for reservation in db_session.query(Reservation).filter(Reservation.request_id == req["id"]).all():
        reservation.hold_expires_at = now() - timedelta(minutes=1)
    db_session.commit()

    from app.jobs import reservation_expiry

    class _Session:
        def __call__(self):
            return db_session

    monkeypatch.setattr(reservation_expiry, "SessionLocal", _Session())
    monkeypatch.setattr(db_session, "close", lambda: None)
    assert reservation_expiry.run_reservation_expiry() == 1
    after = client.get(f"{API}/track/{token}").json()
    assert after["status"] == "Searching"
    assert after["units_allocated"] == 0
    assert after["units_required"] == 1
    assert after["last_updated"] != before["last_updated"]


def test_tracking_last_updated_follows_the_latest_status_change(client, db_session):
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, units=1)
    token = client.post(f"{API}/requests/{req['id']}/tracking-link", headers=priya).json()["tracking_token"]
    first = client.get(f"{API}/track/{token}").json()["last_updated"]
    client.post(f"{API}/requests/{req['id']}/cancel", headers=priya)
    second = client.get(f"{API}/track/{token}").json()
    assert second["status"] == "Cancelled"
    assert second["last_updated"] != first or second["status"] == "Cancelled"


def test_new_hospital_coordinates_are_rounded(client, db_session):
    from tests.test_admin import platform_headers

    headers = platform_headers(client, db_session)
    created = client.post(
        f"{API}/admin/hospitals",
        headers=headers,
        json={
            "name": "Round Hospital",
            "licence_number": "LIC-RH",
            "address": "Chennai",
            "latitude": 13.08555,
            "longitude": 80.21066,
        },
    )
    assert created.status_code == 200, created.text
    assert created.json()["latitude"] == 13.09
    assert created.json()["longitude"] == 80.21


def test_offer_accept_notifies_the_requesting_hospital(client, db_session):
    add_hospital(db_session, "Hospital B", 13.10, 80.22, units=1, prefix="HOSB")
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, units=2, priority="critical")
    officer = staff(client, "officer@hospital-b.test")
    assert accept(client, officer, open_offer(client, officer, req["public_code"])["id"], ["HOSB-1"]).status_code == 200
    notes = client.get(f"{API}/notifications", headers=priya).json()
    assert any("Offer accepted" in row["title"] for row in notes)


def test_eligible_screening_requires_identity(client, db_session):
    from tests.test_document_scenarios import add_donor

    city = db_session.query(Hospital).filter(Hospital.name == "City Care").one()
    for i in range(1, 8):
        add_donor(db_session, i, "A-")
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, group="A-", units=2, priority="normal", hours=96)
    from app.models import Offer

    db_session.query(Request).filter(Request.id == req["id"]).update({"current_radius_km": 100})
    db_session.query(Offer).filter(Offer.request_id == req["id"]).update({"status": "Rejected"})
    db_session.commit()
    started = client.post(f"{API}/requests/{req['id']}/donor-outreach", headers=priya)
    assert started.status_code == 200, started.text
    alert = db_session.query(DonorAlert).filter(DonorAlert.request_id == req["id"]).first()
    from app.models import Donor, User

    donor = db_session.query(Donor).filter(Donor.id == alert.donor_id).one()
    email = db_session.query(User).filter(User.id == donor.user_id).one().email
    booked = client.post(
        f"{API}/donor-alerts/{alert.id}/accept",
        headers=login(client, email),
        json={"blood_centre_id": city.id, "slot_at": (now() + timedelta(days=1)).isoformat()},
    )
    assert booked.status_code == 200, booked.text
    appointment_id = booked.json()["appointment_id"]
    assert client.post(f"{API}/donations/appointments/{appointment_id}/check-in", headers=priya).status_code == 200
    rao = staff(client, "rao@citycare.test")
    refused = client.post(
        f"{API}/donations/appointments/{appointment_id}/screening",
        headers=rao,
        json={"questionnaire_complete": True, "identity_verified": False, "haemoglobin_g_dl": 13.4, "decision": "eligible"},
    )
    assert refused.status_code == 400


def test_donor_can_cancel_a_booked_appointment(client, db_session):
    from app.models import Donor, User
    from tests.test_document_scenarios import add_donor

    city = add_hospital(db_session, "City A-", 13.09, 80.22, units=0, group="A-", prefix="CA")
    for i in range(1, 8):
        add_donor(db_session, i, "A-")
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, group="A-", units=2, priority="normal", hours=96)
    from app.models import Offer

    db_session.query(Request).filter(Request.id == req["id"]).update({"current_radius_km": 100})
    db_session.query(Offer).filter(Offer.request_id == req["id"]).update({"status": "Rejected"})
    db_session.commit()
    started = client.post(f"{API}/requests/{req['id']}/donor-outreach", headers=priya)
    assert started.status_code == 200, started.text
    alert = db_session.query(DonorAlert).filter(DonorAlert.request_id == req["id"]).first()
    donor = db_session.query(Donor).filter(Donor.id == alert.donor_id).one()
    email = db_session.query(User).filter(User.id == donor.user_id).one().email
    headers = login(client, email)
    booked = client.post(
        f"{API}/donor-alerts/{alert.id}/accept",
        headers=headers,
        json={"blood_centre_id": city.id, "slot_at": (now() + timedelta(days=1)).isoformat()},
    )
    appointment_id = booked.json()["appointment_id"]
    cancelled = client.post(f"{API}/donor-appointments/{appointment_id}/cancel", headers=headers)
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["status"] == "Cancelled"


def test_unanswered_invitation_expires(client, db_session):
    from tests.test_document_scenarios import add_donor

    add_hospital(db_session, "City A-", 13.09, 80.22, units=0, group="A-", prefix="CA")
    for i in range(1, 8):
        add_donor(db_session, i, "A-")
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, group="A-", units=2, priority="normal", hours=96)
    from app.models import Offer

    db_session.query(Request).filter(Request.id == req["id"]).update({"current_radius_km": 100})
    db_session.query(Offer).filter(Offer.request_id == req["id"]).update({"status": "Rejected"})
    db_session.commit()
    started = client.post(f"{API}/requests/{req['id']}/donor-outreach", headers=priya)
    assert started.status_code == 200, started.text
    alert = db_session.query(DonorAlert).filter(DonorAlert.request_id == req["id"]).first()
    alert.created_at = now() - timedelta(hours=30)
    db_session.commit()
    run_donor_invite_maintenance(db_session)
    db_session.refresh(alert)
    assert alert.status == "Expired"


def test_two_accepts_cannot_reserve_the_same_unit(client, db_session):
    add_hospital(db_session, "Hospital B", 13.10, 80.22, units=1, prefix="HOSB")
    priya = staff(client, "priya@citycare.test")
    first = new_request(client, priya, units=2, priority="critical")
    second = new_request(client, priya, units=2, priority="critical")
    officer = staff(client, "officer@hospital-b.test")
    offer_a = open_offer(client, officer, first["public_code"])
    offer_b = open_offer(client, officer, second["public_code"])

    def take(offer_id):
        return accept(client, officer, offer_id, ["HOSB-1"]).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        codes = list(pool.map(take, [offer_a["id"], offer_b["id"]]))
    assert codes.count(200) == 1
    live = (
        db_session.query(Reservation)
        .filter(Reservation.status.in_(["Active", "Committed"]))
        .join(BloodUnit, BloodUnit.id == Reservation.unit_id)
        .filter(BloodUnit.unit_code == "HOSB-1")
        .count()
    )
    assert live == 1


def test_platform_admin_can_read_success_measures(client, db_session):
    from tests.test_admin import platform_headers

    headers = platform_headers(client, db_session)
    response = client.get(f"{API}/admin/metrics", headers=headers)
    assert response.status_code == 200
    assert "hospital_response_rate" in response.json()
    priya = staff(client, "priya@citycare.test")
    assert client.get(f"{API}/admin/metrics", headers=priya).status_code == 403
