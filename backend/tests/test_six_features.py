"""Doctor-note upload, lab technician, emergency record, substitution, and demo OTP."""

from datetime import date, datetime, timedelta, timezone
from io import BytesIO

from app.core.enums import RoleName
from app.core.security import hash_password
from app.models import BloodUnit, Hospital, Offer, Request, User, UserRole
from tests.conftest import login, password_for

API = "/api/v1"


def _now():
    return datetime.now(timezone.utc)


def _staff(client, email):
    return login(client, email)


def _add_lab(db):
    city = db.query(Hospital).filter(Hospital.name == "City Care").one()
    user = User(
        email="lab@citycare.test",
        full_name="Lab",
        hashed_password=hash_password(password_for("lab@citycare.test")),
        hospital_id=city.id,
    )
    db.add(user)
    db.flush()
    db.add(UserRole(user_id=user.id, role=RoleName.LAB_TECHNICIAN.value))
    db.commit()


def test_family_can_attach_a_doctor_note_and_staff_can_open_it(client, db_session):
    city = db_session.query(Hospital).filter(Hospital.name == "City Care").one()
    created = client.post(
        f"{API}/public-requests",
        json={
            "hospital_id": city.id,
            "blood_group": "AB+",
            "component": "RED_CELLS",
            "units_required": 2,
            "priority": "urgent",
            "needed_by": (_now() + timedelta(hours=10)).isoformat(),
            "contact_name": "Sunita",
            "contact_email": "sunita@family.test",
            "notes": "Please review",
        },
    ).json()
    uploaded = client.post(
        f"{API}/public-requests/{created['request_id']}/document",
        data={"tracking_token": created["tracking_token"]},
        files={"file": ("note.pdf", BytesIO(b"%PDF-demo"), "application/pdf")},
    )
    assert uploaded.status_code == 200, uploaded.text
    priya = _staff(client, "priya@citycare.test")
    pending = client.get(f"{API}/public-requests/pending", headers=priya).json()
    assert pending[0]["document_name"] == "note.pdf"
    opened = client.get(f"{API}/requests/{created['request_id']}/document", headers=priya)
    assert opened.status_code == 200
    assert opened.content.startswith(b"%PDF")
    harbor = _staff(client, "officer@harbor.test")
    assert client.get(f"{API}/requests/{created['request_id']}/document", headers=harbor).status_code == 403


def test_lab_technician_can_record_tests_but_cannot_clear_or_release(client, db_session):
    _add_lab(db_session)
    lab = _staff(client, "lab@citycare.test")
    assert client.get(f"{API}/donations/appointments", headers=lab).status_code == 200
    assert client.get(f"{API}/inventory/units", headers=lab).status_code == 200
    unit = db_session.query(BloodUnit).filter(BloodUnit.unit_code == "CC-1").one()
    unit.status = "Quarantined"
    db_session.commit()
    recorded = client.post(
        f"{API}/inventory/units/CC-1/test-results",
        headers=lab,
        json={"grouping_ok": True, "infection_screen_ok": True},
    )
    assert recorded.status_code == 200, recorded.text
    assert client.post(f"{API}/inventory/units/CC-1/test-clearance", headers=lab, json={}).status_code == 403
    priya = _staff(client, "priya@citycare.test")
    req = client.post(
        f"{API}/requests",
        headers=priya,
        json={
            "blood_group": "O+",
            "component": "RED_CELLS",
            "units_required": 1,
            "priority": "critical",
            "needed_by": (_now() + timedelta(hours=3)).isoformat(),
        },
    ).json()
    assert client.post(f"{API}/requests/{req['id']}/clinical-release/approve", headers=lab).status_code == 403


def test_compatible_substitution_alerts_a_hospital_with_o_negative_stock(client, db_session):
    harbor = db_session.query(Hospital).filter(Hospital.name == "Harbor").one()
    db_session.add(
        BloodUnit(
            unit_code="HB-ONEG",
            hospital_id=harbor.id,
            blood_group="O-",
            component="RED_CELLS",
            expires_at=date.today() + timedelta(days=12),
            status="Available",
        )
    )
    db_session.commit()
    priya = _staff(client, "priya@citycare.test")
    req = client.post(
        f"{API}/requests",
        headers=priya,
        json={
            "blood_group": "A+",
            "component": "RED_CELLS",
            "units_required": 1,
            "priority": "critical",
            "needed_by": (_now() + timedelta(hours=3)).isoformat(),
        },
    ).json()
    assert req["remaining_shortage"] == 1
    row = db_session.query(Request).filter(Request.id == req["id"]).one()
    row.current_radius_km = 100
    for offer in db_session.query(Offer).filter(Offer.request_id == req["id"]).all():
        offer.status = "Expired"
    db_session.commit()
    too_soon = client.post(f"{API}/requests/{req['id']}/substitution", headers=priya)
    # Search is marked exhausted above, so substitution can start.
    assert too_soon.status_code == 200, too_soon.text
    body = too_soon.json()
    assert body["allow_compatible_substitution"] is True
    assert any(offer["status"] == "Open" for offer in body["offers"])
    officer = _staff(client, "officer@harbor.test")
    accepted = client.post(
        f"{API}/offers/{[o['id'] for o in body['offers'] if o['status']=='Open'][0]}/accept",
        headers=officer,
        json={"unit_codes": ["HB-ONEG"]},
    )
    assert accepted.status_code == 200, accepted.text


def test_emergency_protocol_is_recorded_and_does_not_release_units(client, db_session):
    priya = _staff(client, "priya@citycare.test")
    req = client.post(
        f"{API}/requests",
        headers=priya,
        json={
            "blood_group": "A+",
            "component": "RED_CELLS",
            "units_required": 2,
            "priority": "critical",
            "needed_by": (_now() + timedelta(hours=3)).isoformat(),
        },
    ).json()
    row = db_session.query(Request).filter(Request.id == req["id"]).one()
    row.current_radius_km = 100
    for offer in db_session.query(Offer).filter(Offer.request_id == req["id"]).all():
        offer.status = "Expired"
    db_session.commit()
    recorded = client.post(
        f"{API}/requests/{req['id']}/emergency-protocol",
        headers=priya,
        json={"reason": "Hospital emergency stock protocol started"},
    )
    assert recorded.status_code == 200, recorded.text
    body = recorded.json()
    assert body["emergency_reason"] == "Hospital emergency stock protocol started"
    assert body["status"] != "Released for dispatch"
    rao = _staff(client, "rao@citycare.test")
    assert client.post(f"{API}/requests/{req['id']}/clinical-release/approve", headers=rao).status_code == 400


def test_demo_otp_signs_in_a_donor_and_opens_family_tracking(client, db_session):
    asked = client.post(f"{API}/auth/otp/request", json={"email": "donor@ebcn.test"})
    assert asked.status_code == 200, asked.text
    code = asked.json()["demo_code"]
    verified = client.post(f"{API}/auth/otp/verify", json={"email": "donor@ebcn.test", "code": code})
    assert verified.status_code == 200, verified.text
    assert "donor" in verified.json()["roles"]
    assert client.post(f"{API}/auth/otp/verify", json={"email": "donor@ebcn.test", "code": code}).status_code == 400

    city = db_session.query(Hospital).filter(Hospital.name == "City Care").one()
    created = client.post(
        f"{API}/public-requests",
        json={
            "hospital_id": city.id,
            "blood_group": "AB+",
            "component": "RED_CELLS",
            "units_required": 1,
            "priority": "normal",
            "needed_by": (_now() + timedelta(days=4)).isoformat(),
            "contact_name": "Sunita",
            "contact_email": "sunita@family.test",
        },
    ).json()
    family = client.post(
        f"{API}/track/otp/request",
        json={"public_code": created["public_code"], "email": "sunita@family.test"},
    )
    assert family.status_code == 200, family.text
    tracked = client.post(
        f"{API}/track/otp/verify",
        json={"public_code": created["public_code"], "email": "sunita@family.test", "code": family.json()["demo_code"]},
    )
    assert tracked.status_code == 200, tracked.text
    assert tracked.json()["public_code"] == created["public_code"]
    assert tracked.json()["units_allocated"] == 0
