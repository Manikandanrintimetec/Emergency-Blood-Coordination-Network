import pytest

from app.models import Donor, Notification
from app.rules.donor_rules import within_donor_radius
from app.rules.pincode import distance_km, donor_point
from tests.conftest import login
from tests.test_admin import platform_headers
from tests.test_document_scenarios import add_donor, new_request, staff
from tests.test_donor_flow_fixes import API, _alerts, _city


def _register(client, pincode):
    return client.post(
        f"{API}/donors/register",
        json={
            "email": "pin@ebcn.test",
            "full_name": "Pin Donor",
            "password": "Donor-Pass-2026",
            "blood_group": "O-",
            "home_pincode": pincode,
            "age": 30,
            "weight_kg": 60,
            "consent": True,
        },
    )


def _donor_at(db, n, pincode):
    donor = add_donor(db, n, "O-")
    donor.home_pincode = pincode
    db.commit()
    return donor


def _planned_request(client):
    priya = staff(client, "priya@citycare.test")
    return priya, new_request(client, priya, group="O-", units=1, priority="normal", hours=120)


def test_donor_point_uses_the_full_pincode():
    assert donor_point("600040") != donor_point("600017")
    assert distance_km(11.0, 76.96, "641001") < 20


def test_donor_point_falls_back_to_the_three_digit_area():
    assert donor_point("600000") is not None
    assert distance_km(13.08, 80.21, "600000") < 50


@pytest.mark.parametrize("pincode", ["", "60004", "6000400", "060040", "abcdef", "60 040"])
def test_registration_rejects_a_malformed_pincode(client, pincode):
    response = _register(client, pincode)
    assert response.status_code == 400
    assert response.json()["detail"] == "Enter a 6-digit PIN code"


def test_registration_rejects_an_unknown_pincode(client):
    response = _register(client, "999999")
    assert response.status_code == 400
    assert "could not find" in response.json()["detail"]


def test_registration_stores_a_trimmed_pincode(client, db_session):
    response = _register(client, " 641001 ")
    assert response.status_code == 200, response.text
    assert db_session.get(Donor, response.json()["donor_id"]).home_pincode == "641001"


def test_profile_update_rejects_an_invalid_pincode(client):
    donor = login(client, "donor@ebcn.test")
    response = client.put(f"{API}/donors/me", headers=donor, json={"home_pincode": "12", "blood_group": "O+"})
    assert response.status_code == 400
    profile = client.get(f"{API}/donors/me", headers=donor).json()
    assert profile["home_pincode"] == "600001" and profile["blood_group"] == "AB+"


def test_existing_donor_with_an_unknown_pincode_is_told_why(client, db_session):
    donor = db_session.query(Donor).one()
    donor.home_pincode = "999999"
    db_session.commit()
    body = client.get(f"{API}/donors/me/eligibility", headers=login(client, "donor@ebcn.test")).json()
    assert body["eligible_for_invite"] is False
    assert any("PIN code" in reason for reason in body["reasons"])


def test_donor_radius_includes_the_exact_limit():
    assert within_donor_radius(50, 50)
    assert not within_donor_radius(50.1, 50)


def test_outreach_invites_only_donors_within_the_radius(client, db_session):
    near = _donor_at(db_session, 1, "600040")
    _donor_at(db_session, 2, "641001")
    _, req = _planned_request(client)
    assert [alert.donor_id for alert in _alerts(db_session, req["id"])] == [near.id]


def test_outreach_without_donors_in_range_notifies_the_hospital(client, db_session):
    _donor_at(db_session, 1, "641001")
    priya, req = _planned_request(client)
    body = client.post(f"{API}/requests/{req['id']}/donor-outreach", headers=priya).json()
    assert body["invited"] == 0 and body["donor_max_radius_km"] == 50
    note = db_session.query(Notification).filter(Notification.title == f"No donors in range {req['public_code']}").one()
    assert note.hospital_id == _city(db_session).id and "50 km" in note.body


def test_admin_change_to_the_donor_radius_takes_effect(client, db_session):
    far = _donor_at(db_session, 1, "641001")
    priya, req = _planned_request(client)
    assert _alerts(db_session, req["id"]) == []
    root = platform_headers(client, db_session)
    assert client.put(f"{API}/admin/config", headers=root, json={"donor_max_radius_km": 0}).status_code == 422
    assert client.put(f"{API}/admin/config", headers=priya, json={"donor_max_radius_km": 500}).status_code == 403
    saved = client.put(f"{API}/admin/config", headers=root, json={"donor_max_radius_km": 500})
    assert saved.json()["donor_max_radius_km"] == 500
    body = client.post(f"{API}/requests/{req['id']}/donor-outreach", headers=priya).json()
    assert body["invited"] == 1
    assert _alerts(db_session, req["id"])[0].donor_id == far.id
