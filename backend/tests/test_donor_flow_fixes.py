from datetime import timedelta

from app.core.enums import RoleName
from app.models import Donor, DonorAlert, Hospital, Request, Reservation, Transfer, User
from app.rules.donor_rules import booking_slots
from tests.conftest import login
from tests.test_document_scenarios import (
    add_donor,
    add_unit,
    add_user,
    get_request,
    new_request,
    now,
    parse,
    staff,
)

API = "/api/v1"


def _city(db):
    return db.query(Hospital).filter(Hospital.name == "City Care").one()


def _donor_headers(client, db, alert):
    donor = db.query(Donor).filter(Donor.id == alert.donor_id).one()
    return login(client, db.query(User).filter(User.id == donor.user_id).one().email)


def _alerts(db, request_id, status=None):
    query = db.query(DonorAlert).filter(DonorAlert.request_id == request_id)
    if status:
        query = query.filter(DonorAlert.status == status)
    return query.order_by(DonorAlert.id).all()


def _planned(client, db, donors=6, units=1):
    for n in range(1, donors + 1):
        add_donor(db, n, "O-")
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, group="O-", units=units, priority="normal", hours=120)
    return priya, req


def _book(client, db, alert, centre_id):
    headers = _donor_headers(client, db, alert)
    response = client.post(
        f"{API}/donor-alerts/{alert.id}/accept",
        headers=headers,
        json={"blood_centre_id": centre_id, "slot_at": (now() + timedelta(days=1)).isoformat()},
    )
    assert response.status_code == 200, response.text
    return headers, response.json()["appointment_id"]


def test_new_planned_request_without_any_hospital_stock_invites_donors(client, db_session):
    _, req = _planned(client, db_session)
    assert req["offers"] == []
    assert req["status"] == "Donor outreach"
    assert len(_alerts(db_session, req["id"], "Invited")) == 3


def test_new_critical_request_without_any_hospital_stock_invites_no_donors(client, db_session):
    add_donor(db_session, 1, "O-")
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, group="O-", units=1, priority="critical", hours=120)
    assert _alerts(db_session, req["id"]) == []
    assert req["status"] == "Searching"


def test_one_decline_invites_one_replacement(client, db_session):
    _, req = _planned(client, db_session)
    first = _alerts(db_session, req["id"])[0]
    response = client.post(f"{API}/donor-alerts/{first.id}/decline", headers=_donor_headers(client, db_session, first))
    assert response.status_code == 200, response.text
    assert len(_alerts(db_session, req["id"], "Invited")) == 3
    assert len(_alerts(db_session, req["id"])) == 4


def test_manual_outreach_reports_open_invitations(client, db_session):
    priya, req = _planned(client, db_session)
    body = client.post(f"{API}/requests/{req['id']}/donor-outreach", headers=priya).json()
    assert body["invited"] == 0
    assert body["open_invites"] == 3


def test_manual_outreach_without_donors_reports_zero(client, db_session):
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, group="O-", units=1, priority="normal", hours=120)
    body = client.post(f"{API}/requests/{req['id']}/donor-outreach", headers=priya).json()
    assert body["invited"] == 0 and body["open_invites"] == 0


def test_donor_outreach_keeps_reserved_units_until_needed_by(client, db_session):
    add_unit(db_session, _city(db_session), "CC-O1", "O-")
    priya, req = _planned(client, db_session, units=2)
    after = get_request(client, priya, req["id"])
    hold = parse(after["reservations"][0]["hold_expires_at"])
    assert abs((hold - parse(after["needed_by"])).total_seconds()) < 2


def test_cleared_donor_unit_is_held_until_needed_by(client, db_session):
    priya, req = _planned(client, db_session)
    _, appointment_id = _book(client, db_session, _alerts(db_session, req["id"])[0], _city(db_session).id)
    rao = staff(client, "rao@citycare.test")
    base = f"{API}/donations/appointments/{appointment_id}"
    assert client.post(f"{base}/check-in", headers=priya).status_code == 200
    assert client.post(f"{base}/screening", headers=rao, json={"questionnaire_complete": True, "identity_verified": True, "haemoglobin_g_dl": 13.5, "decision": "eligible"}).status_code == 200
    assert client.post(f"{base}/collect", headers=priya, json={"unit_code": "DON-H1"}).status_code == 200
    listed = client.get(f"{API}/donations/appointments", headers=rao).json()
    assert listed[0]["unit_code"] == "DON-H1" and listed[0]["screening"] == "eligible"
    tests = {"grouping_ok": True, "infection_screen_ok": True}
    assert client.post(f"{API}/inventory/units/DON-H1/test-results", headers=priya, json=tests).status_code == 200
    assert client.post(f"{API}/inventory/units/DON-H1/test-clearance", headers=rao, json={}).status_code == 200
    reservation = db_session.query(Reservation).filter(Reservation.request_id == req["id"]).one()
    hold = parse(reservation.hold_expires_at.isoformat())
    assert abs((hold - parse(req["needed_by"])).total_seconds()) < 2
    assert db_session.query(Transfer).count() == 0
    assert client.get(f"{API}/donations/appointments", headers=rao).json() == []


def test_appointment_list_is_scoped_to_the_blood_centre(client, db_session):
    priya, req = _planned(client, db_session)
    donor, appointment_id = _book(client, db_session, _alerts(db_session, req["id"])[0], _city(db_session).id)
    mine = client.get(f"{API}/donations/appointments", headers=priya).json()
    assert [row["id"] for row in mine] == [appointment_id]
    assert mine[0]["request_code"] == req["public_code"]
    harbor = staff(client, "officer@harbor.test")
    assert client.get(f"{API}/donations/appointments", headers=harbor).json() == []
    assert client.get(f"{API}/donations/appointments", headers=donor).status_code == 403
    alert = client.get(f"{API}/donors/me/alerts", headers=donor).json()[0]
    assert alert["appointment_id"] == appointment_id
    assert alert["request_code"] == req["public_code"]
    assert alert["appointment_slot_at"]


def test_outreach_rules_expose_the_configured_lead_time(client, db_session):
    priya = staff(client, "priya@citycare.test")
    assert client.get(f"{API}/donor-outreach/rules", headers=priya).json() == {"donor_lead_time_hours": 72}
    rao = staff(client, "rao@citycare.test")
    assert client.get(f"{API}/donor-outreach/rules", headers=rao).status_code == 403


def _harbor(db):
    return db.query(Hospital).filter(Hospital.name == "Harbor").one()


def test_booking_options_list_nearest_centres_and_default_to_the_requesting_hospital(client, db_session):
    _, req = _planned(client, db_session)
    alert = _alerts(db_session, req["id"])[0]
    body = client.get(
        f"{API}/donor-alerts/{alert.id}/booking-options", headers=_donor_headers(client, db_session, alert)
    ).json()
    assert [c["name"] for c in body["centres"]] == ["Harbor", "City Care"]
    assert all(c["address"] and c["distance_km"] is not None for c in body["centres"])
    assert body["default_centre_id"] == _city(db_session).id
    assert len(body["slots"]) == 3


def test_booking_options_are_private_to_the_invited_donor(client, db_session):
    priya, req = _planned(client, db_session)
    first, second = _alerts(db_session, req["id"])[:2]
    url = f"{API}/donor-alerts/{first.id}/booking-options"
    assert client.get(url, headers=_donor_headers(client, db_session, second)).status_code == 404
    assert client.get(url, headers=priya).status_code == 403


def test_booking_options_hide_inactive_centres_and_unknown_distances(client, db_session):
    _, req = _planned(client, db_session)
    alert = _alerts(db_session, req["id"])[0]
    _harbor(db_session).status = "suspended"
    db_session.get(Donor, alert.donor_id).home_pincode = "999999"
    db_session.commit()
    headers = _donor_headers(client, db_session, alert)
    centres = client.get(f"{API}/donor-alerts/{alert.id}/booking-options", headers=headers).json()["centres"]
    assert [(c["name"], c["distance_km"]) for c in centres] == [("City Care", None)]
    refused = client.post(
        f"{API}/donor-alerts/{alert.id}/accept",
        headers=headers,
        json={"blood_centre_id": _harbor(db_session).id, "slot_at": (now() + timedelta(days=1)).isoformat()},
    )
    assert refused.status_code == 400


def test_booking_slots_stop_before_needed_by():
    start = now()
    slots = booking_slots(now=start)
    assert booking_slots(slots[1], now=start) == slots[:1]
    assert booking_slots(slots[0], now=start) == []


def test_accepting_a_slot_outside_the_booking_window_is_refused(client, db_session):
    _, req = _planned(client, db_session)
    alert = _alerts(db_session, req["id"])[0]
    headers = _donor_headers(client, db_session, alert)
    needed_by = parse(db_session.get(Request, req["id"]).needed_by.isoformat())
    for slot in (needed_by, needed_by + timedelta(hours=1), now() - timedelta(hours=1)):
        response = client.post(
            f"{API}/donor-alerts/{alert.id}/accept",
            headers=headers,
            json={"blood_centre_id": _city(db_session).id, "slot_at": slot.isoformat()},
        )
        assert response.status_code == 400, response.text
    db_session.expire_all()
    assert db_session.get(DonorAlert, alert.id).status == "Invited"


def test_booking_reports_the_chosen_centre_and_time(client, db_session):
    _, req = _planned(client, db_session)
    alert = _alerts(db_session, req["id"])[0]
    headers = _donor_headers(client, db_session, alert)
    slot = now() + timedelta(days=1)
    body = client.post(
        f"{API}/donor-alerts/{alert.id}/accept",
        headers=headers,
        json={"blood_centre_id": _harbor(db_session).id, "slot_at": slot.isoformat()},
    ).json()
    assert body["blood_centre_name"] == "Harbor"
    assert parse(body["slot_at"]) == slot
    listed = client.get(f"{API}/donors/me/alerts", headers=headers).json()[0]
    assert listed["blood_centre_name"] == "Harbor"
    assert listed["blood_group"] == "O-" and listed["needed_by"]


def test_unit_donated_at_another_centre_is_transferred_to_the_requesting_hospital(client, db_session):
    _, req = _planned(client, db_session)
    harbor = _harbor(db_session)
    add_user(db_session, "doc@harbor.test", RoleName.MEDICAL_OFFICER.value, harbor.id)
    _, appointment_id = _book(client, db_session, _alerts(db_session, req["id"])[0], harbor.id)
    officer = staff(client, "officer@harbor.test")
    doctor = staff(client, "doc@harbor.test")
    base = f"{API}/donations/appointments/{appointment_id}"
    assert client.post(f"{base}/check-in", headers=officer).status_code == 200
    screening = {"questionnaire_complete": True, "identity_verified": True, "haemoglobin_g_dl": 13.5, "decision": "eligible"}
    assert client.post(f"{base}/screening", headers=doctor, json=screening).status_code == 200
    assert client.post(f"{base}/collect", headers=officer, json={"unit_code": "DON-T1"}).status_code == 200
    tests = {"grouping_ok": True, "infection_screen_ok": True}
    assert client.post(f"{API}/inventory/units/DON-T1/test-results", headers=officer, json=tests).status_code == 200
    assert client.post(f"{API}/inventory/units/DON-T1/test-clearance", headers=doctor, json={}).status_code == 200
    reservation = db_session.query(Reservation).filter(Reservation.request_id == req["id"]).one()
    transfer = db_session.query(Transfer).filter(Transfer.reservation_id == reservation.id).one()
    assert transfer.from_hospital_id == harbor.id
    assert transfer.to_hospital_id == _city(db_session).id
    assert transfer.status == "Pending dispatch"
