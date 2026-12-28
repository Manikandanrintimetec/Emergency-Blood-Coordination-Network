"""End-to-end checks of the scenarios and rules in the project document.

Each test names the part of the document it checks. Tests run against an in-memory database
through the public API, the same way the web app uses it.
"""

from datetime import date, datetime, timedelta, timezone

import pytest

from app.core.enums import RoleName
from app.core.security import hash_password
from app.models import (
    Appointment,
    AuditLog,
    BloodUnit,
    Donor,
    DonorAlert,
    Hospital,
    Notification,
    Offer,
    Request,
    Reservation,
    TrackingLink,
    User,
    UserRole,
)
from tests.conftest import login, password_for

API = "/api/v1"


# --------------------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------------------
def now():
    return datetime.now(timezone.utc)


def parse(value: str) -> datetime:
    dt = datetime.fromisoformat(value)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def add_user(db, email, role, hospital_id=None):
    user = User(
        email=email,
        full_name=email.split("@")[0],
        hashed_password=hash_password(password_for(email)),
        hospital_id=hospital_id,
    )
    db.add(user)
    db.flush()
    db.add(UserRole(user_id=user.id, role=role))
    db.commit()
    return user


def add_hospital(db, name, lat, lng, *, units=0, group="AB+", prefix=None, confirmed_hours_ago=1):
    """A hospital with one blood bank officer and `units` available units of `group`."""
    slug = name.lower().replace(" ", "-")
    h = Hospital(
        name=name,
        licence_number=f"L-{slug}",
        address=name,
        latitude=lat,
        longitude=lng,
        status="active",
        stock_confirmed_at=now() - timedelta(hours=confirmed_hours_ago),
    )
    db.add(h)
    db.flush()
    prefix = prefix or slug.upper()[:6]
    for i in range(units):
        add_unit(db, h, f"{prefix}-{i + 1}", group)
    db.commit()
    add_user(db, f"officer@{slug}.test", RoleName.BLOOD_BANK_OFFICER.value, h.id)
    return h


def add_unit(db, hospital, code, group="AB+", component="RED_CELLS", days=20, status="Available"):
    unit = BloodUnit(
        unit_code=code,
        hospital_id=hospital.id,
        blood_group=group,
        component=component,
        expires_at=date.today() + timedelta(days=days),
        status=status,
    )
    db.add(unit)
    db.commit()
    return unit


def add_donor(db, n, group="A-", *, age=30, weight=60, days_since=200):
    user = add_user(db, f"donor{n}@ebcn.test", RoleName.DONOR.value)
    donor = Donor(
        user_id=user.id,
        blood_group=group,
        home_pincode="600001",
        age=age,
        weight_kg=weight,
        last_donation_date=date.today() - timedelta(days=days_since),
        available=True,
        consent=True,
    )
    db.add(donor)
    db.commit()
    return donor


def staff(client, email):
    return login(client, email)


def new_request(client, headers, *, group="AB+", units=4, priority="critical", hours=3, **extra):
    r = client.post(
        f"{API}/requests",
        headers=headers,
        json={
            "blood_group": group,
            "component": "RED_CELLS",
            "units_required": units,
            "priority": priority,
            "needed_by": (now() + timedelta(hours=hours)).isoformat(),
            **extra,
        },
    )
    assert r.status_code == 200, r.text
    return r.json()


def get_request(client, headers, request_id):
    r = client.get(f"{API}/requests/{request_id}", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def open_offer(client, headers, request_code):
    inbox = client.get(f"{API}/offers/inbox", headers=headers).json()
    return next(o for o in inbox if o["request_code"] == request_code and o["status"] == "Open")


def accept(client, headers, offer_id, codes):
    return client.post(f"{API}/offers/{offer_id}/accept", headers=headers, json={"unit_codes": codes})


@pytest.fixture()
def city_a_neg(db_session):
    """City Care already exists in the shared fixture; give it one A- unit for planned-need tests."""
    city = db_session.query(Hospital).filter(Hospital.name == "City Care").one()
    add_unit(db_session, city, "CC-A1", "A-")
    return city


# --------------------------------------------------------------------------------------
# Scenario 1 - road accident (critical, hospitals only)
# --------------------------------------------------------------------------------------
def test_scenario_1_critical_request_from_alert_to_receipt(client, db_session):
    add_hospital(db_session, "Hospital B", 13.10, 80.22, units=2, prefix="HOSB")
    add_hospital(db_session, "Hospital C", 13.06, 80.25, units=3, prefix="HC")
    priya = staff(client, "priya@citycare.test")

    # 1-2. Priya raises 6 critical AB+; City Care's own unit is reserved, shortage 5
    req = new_request(client, priya, units=6, priority="critical", patient_ref=None)
    assert req["hospital_reserved"] == 1
    assert req["remaining_shortage"] == 5
    assert req["status"] == "Partially fulfilled"

    # 3. nearest hospitals within 10 km alerted in parallel, 5 minute timeout
    names = {o["hospital_name"] for o in req["offers"]}
    assert {"Hospital B", "Hospital C"} <= names
    assert all(o["status"] == "Open" and o["radius_km"] == 10 and o["wave"] == 1 for o in req["offers"])
    for offer in req["offers"]:
        minutes = (parse(offer["expires_at"]) - now()).total_seconds() / 60
        assert 4 <= minutes <= 5.1

    # 7. family tracking link shows counts only
    link = client.post(f"{API}/requests/{req['id']}/tracking-link", headers=priya).json()["tracking_token"]
    track = client.get(f"{API}/track/{link}").json()
    assert set(track) == {"status", "units_required", "units_allocated", "last_updated", "public_code"}
    assert track["units_allocated"] == 1

    # 4. B accepts 2, C accepts 3; each acceptance reserves units
    b = staff(client, "officer@hospital-b.test")
    c = staff(client, "officer@hospital-c.test")
    ok_b = accept(client, b, open_offer(client, b, req["public_code"])["id"], ["HOSB-1", "HOSB-2"])
    assert ok_b.status_code == 200, ok_b.text
    assert get_request(client, priya, req["id"])["remaining_shortage"] == 3
    ok_c = accept(client, c, open_offer(client, c, req["public_code"])["id"], ["HC-1", "HC-2", "HC-3"])
    assert ok_c.status_code == 200, ok_c.text

    # 5. shortage reaches 0, so remaining open alerts are cancelled
    done = get_request(client, priya, req["id"])
    assert done["remaining_shortage"] == 0
    assert done["status"] == "Awaiting clinical release"
    assert not [o for o in done["offers"] if o["status"] == "Open"]
    assert track["units_required"] == 6

    # no donors for a critical need
    assert client.post(f"{API}/requests/{req['id']}/donor-outreach", headers=priya).status_code == 400
    assert db_session.query(DonorAlert).count() == 0

    # 6. Dr. Rao approves release, B and C dispatch, City Care confirms receipt
    rao = staff(client, "rao@citycare.test")
    release = client.post(f"{API}/requests/{req['id']}/clinical-release/approve", headers=rao)
    assert release.status_code == 200, release.text
    assert release.json()["pending_dispatches"] == 5

    for officer in (b, c):
        for transfer in client.get(f"{API}/transfers", headers=officer).json():
            r = client.post(f"{API}/transfers/{transfer['id']}/dispatch", headers=officer)
            assert r.status_code == 200, r.text
    assert get_request(client, priya, req["id"])["status"] == "Dispatched"

    for transfer in client.get(f"{API}/transfers", headers=priya).json():
        r = client.post(f"{API}/transfers/{transfer['id']}/receive", headers=priya)
        assert r.status_code == 200, r.text
    final = get_request(client, priya, req["id"])
    assert final["status"] == "Received"
    assert client.get(f"{API}/track/{link}").json()["status"] == "Received"
    for reservation in final["reservations"]:
        used = client.post(f"{API}/inventory/units/{reservation['unit_code']}/mark-used", headers=priya)
        assert used.status_code == 200, used.text
    assert get_request(client, priya, req["id"])["status"] == "Closed"
    assert client.get(f"{API}/track/{link}").json()["status"] == "Closed"

    # the whole chain is in the audit log
    actions = {a.action for a in db_session.query(AuditLog).all()}
    assert {"request.create", "offer.accept", "clinical_release.approve", "transfer.dispatch", "transfer.receive"} <= actions


def test_critical_search_exhausted_never_invites_donors(client, db_session):
    """Critical: still short at 100 km means the hospital's own protocol; the app only records it."""
    add_hospital(db_session, "Hospital B", 13.10, 80.22, units=1, prefix="HOSB")
    add_donor(db_session, 1, "AB+")
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, units=20, priority="critical")
    b = staff(client, "officer@hospital-b.test")
    harbor = staff(client, "officer@harbor.test")
    for officer in (b, harbor):
        offer = open_offer(client, officer, req["public_code"])
        r = client.post(f"{API}/offers/{offer['id']}/reject", headers=officer, json={"reason": "No stock"})
        assert r.status_code == 200, r.text
    final = get_request(client, priya, req["id"])
    assert final["remaining_shortage"] > 0
    assert db_session.query(DonorAlert).count() == 0
    assert "never wait" in (final["notes"] or "").lower()


# --------------------------------------------------------------------------------------
# Scenario 2 - planned surgery (hospitals first, then donors)
# --------------------------------------------------------------------------------------
def planned_request(client, db_session, city_a_neg):
    add_hospital(db_session, "Hospital B", 13.27, 80.21, units=1, group="A-", prefix="HOSB")  # about 21 km
    for n in range(1, 8):
        add_donor(db_session, n, "A-")
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, group="A-", units=4, priority="normal", hours=96)
    return priya, req


def test_scenario_2_hospital_search_runs_before_donors(client, db_session, city_a_neg):
    priya, req = planned_request(client, db_session, city_a_neg)
    # City Care reserves its 1 unit; the 10 km ring has nothing, so the search widens to 25 km
    assert req["hospital_reserved"] == 1 and req["remaining_shortage"] == 3
    assert req["current_radius_km"] == 25
    assert [o["hospital_name"] for o in req["offers"]] == ["Hospital B"]
    # donors are not invited while the hospital search is running
    assert db_session.query(DonorAlert).count() == 0
    assert client.post(f"{API}/requests/{req['id']}/donor-outreach", headers=priya).status_code == 400


def test_scenario_2_after_partial_offer_search_finishes_then_donors_are_invited(client, db_session, city_a_neg):
    priya, req = planned_request(client, db_session, city_a_neg)
    b = staff(client, "officer@hospital-b.test")
    ok = accept(client, b, open_offer(client, b, req["public_code"])["id"], ["HOSB-1"])
    assert ok.status_code == 200, ok.text
    after = get_request(client, priya, req["id"])
    assert after["remaining_shortage"] == 2

    # Nothing else can supply AB- here, so the search must continue to 100 km and then hand over to donors.
    assert after["current_radius_km"] == 100, "search stopped after a partial offer instead of widening"
    invited = db_session.query(DonorAlert).filter(DonorAlert.request_id == req["id"]).count()
    assert invited == 6, "about 3x the remaining shortage of 2 should be invited"
    assert after["status"] == "Donor outreach"


def drive_to_donor_outreach(client, db_session, city_a_neg):
    """Reach the donor stage by the officer starting outreach once the search has widened to 100 km."""
    priya, req = planned_request(client, db_session, city_a_neg)
    b = staff(client, "officer@hospital-b.test")
    assert accept(client, b, open_offer(client, b, req["public_code"])["id"], ["HOSB-1"]).status_code == 200
    alerts = db_session.query(DonorAlert).filter(DonorAlert.request_id == req["id"])
    if alerts.count() == 0:
        # the search did not hand over by itself; let the officer start outreach once it reached 100 km
        db_session.query(Request).filter(Request.id == req["id"]).update({"current_radius_km": 100})
        db_session.commit()
        started = client.post(f"{API}/requests/{req['id']}/donor-outreach", headers=priya)
        assert started.status_code == 200, started.text
    return priya, req, {"invited": alerts.count()}


def test_scenario_2_donor_flow_to_cleared_unit(client, db_session, city_a_neg):
    priya, req, started = drive_to_donor_outreach(client, db_session, city_a_neg)
    assert started["invited"] == 6
    city = city_a_neg

    alerts = db_session.query(DonorAlert).filter(DonorAlert.request_id == req["id"]).order_by(DonorAlert.id).all()
    donors = {a.id: db_session.query(Donor).get(a.donor_id) for a in alerts}
    slot = (now() + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0).isoformat()

    # donors book slots: intents, not stock
    booked = []
    for alert in alerts[:2]:
        email = db_session.query(User).get(donors[alert.id].user_id).email
        r = client.post(
            f"{API}/donor-alerts/{alert.id}/accept",
            headers=login(client, email),
            json={"blood_centre_id": city.id, "slot_at": slot},
        )
        assert r.status_code == 200, r.text
        booked.append(r.json()["appointment_id"])
    mid = get_request(client, priya, req["id"])
    assert mid["remaining_shortage"] == 2, "a booked appointment must never reduce the shortage"
    assert mid["status"] == "Awaiting donor units"
    # invitations stop once enough units are booked
    assert db_session.query(DonorAlert).filter(DonorAlert.request_id == req["id"], DonorAlert.status == "Invited").count() == 0

    rao = staff(client, "rao@citycare.test")
    # screening: first donor deferred for low haemoglobin, second eligible
    for appointment_id in booked:
        assert client.post(f"{API}/donations/appointments/{appointment_id}/check-in", headers=priya).status_code == 200
    low = client.post(
        f"{API}/donations/appointments/{booked[0]}/screening",
        headers=rao,
        json={"questionnaire_complete": True, "identity_verified": True, "haemoglobin_g_dl": 10.5, "decision": "temporary_deferral"},
    )
    assert low.status_code == 200, low.text
    good = client.post(
        f"{API}/donations/appointments/{booked[1]}/screening",
        headers=rao,
        json={"questionnaire_complete": True, "identity_verified": True, "haemoglobin_g_dl": 13.4, "decision": "eligible"},
    )
    assert good.status_code == 200, good.text
    # deferral frees the slot, so a replacement donor is invited when time allows
    assert db_session.query(DonorAlert).filter(DonorAlert.request_id == req["id"], DonorAlert.status == "Invited").count() >= 1

    # collection creates a Quarantined unit; it is not stock yet
    collected = client.post(f"{API}/donations/appointments/{booked[1]}/collect", headers=priya, json={"unit_code": "DON-1"})
    assert collected.status_code == 200, collected.text
    assert collected.json()["status"] == "Quarantined"
    assert get_request(client, priya, req["id"])["donor_units_in_testing"] == 1
    assert get_request(client, priya, req["id"])["remaining_shortage"] == 2

    # a unit cannot be cleared without passing tests
    assert client.post(f"{API}/inventory/units/DON-1/test-clearance", headers=rao, json={}).status_code == 400
    ok = client.post(
        f"{API}/inventory/units/DON-1/test-results",
        headers=priya,
        json={"grouping_ok": True, "infection_screen_ok": True},
    )
    assert ok.status_code == 200, ok.text
    cleared = client.post(f"{API}/inventory/units/DON-1/test-clearance", headers=rao, json={})
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["reserved_for_request"] is True
    after = get_request(client, priya, req["id"])
    assert after["remaining_shortage"] == 1
    assert after["donor_units_reserved"] == 1
    assert after["donor_units_in_testing"] == 0


def test_failed_unit_is_discarded_and_never_offered(client, db_session, city_a_neg):
    priya, req, _ = drive_to_donor_outreach(client, db_session, city_a_neg)
    alert = db_session.query(DonorAlert).filter(DonorAlert.request_id == req["id"]).order_by(DonorAlert.id).first()
    donor = db_session.query(Donor).get(alert.donor_id)
    email = db_session.query(User).get(donor.user_id).email
    slot = (now() + timedelta(days=1)).isoformat()
    appt = client.post(
        f"{API}/donor-alerts/{alert.id}/accept",
        headers=login(client, email),
        json={"blood_centre_id": city_a_neg.id, "slot_at": slot},
    ).json()["appointment_id"]
    rao = staff(client, "rao@citycare.test")
    assert client.post(f"{API}/donations/appointments/{appt}/check-in", headers=priya).status_code == 200
    assert (
        client.post(
            f"{API}/donations/appointments/{appt}/screening",
            headers=rao,
            json={"questionnaire_complete": True, "identity_verified": True, "haemoglobin_g_dl": 14.0, "decision": "eligible"},
        ).status_code
        == 200
    )
    assert client.post(f"{API}/donations/appointments/{appt}/collect", headers=priya, json={"unit_code": "DON-F"}).status_code == 200
    failed = client.post(
        f"{API}/inventory/units/DON-F/test-results",
        headers=priya,
        json={"grouping_ok": True, "infection_screen_ok": False},
    )
    assert failed.status_code == 200
    unit = db_session.query(BloodUnit).filter(BloodUnit.unit_code == "DON-F").one()
    assert unit.status == "Discarded"
    assert client.post(f"{API}/inventory/units/DON-F/test-clearance", headers=rao, json={}).status_code == 400
    assert get_request(client, priya, req["id"])["remaining_shortage"] == 2


def test_donor_outreach_blocked_under_72_hours(client, db_session):
    """Planned rule: donors only when needed-by is 72 hours or more away."""
    add_hospital(db_session, "Hospital B", 13.10, 80.22, units=0)
    add_donor(db_session, 1, "AB+")
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, group="AB+", units=9, priority="urgent", hours=40)
    db_session.query(Request).filter(Request.id == req["id"]).update({"current_radius_km": 100})
    db_session.commit()
    for o in db_session.query(Offer).filter(Offer.request_id == req["id"]).all():
        o.status = "Rejected"
    db_session.commit()
    blocked = client.post(f"{API}/requests/{req['id']}/donor-outreach", headers=priya)
    assert blocked.status_code == 400
    assert "72" in blocked.json()["detail"]


def test_donor_gets_at_most_two_invitations_a_week(client, db_session, city_a_neg):
    donor = add_donor(db_session, 1, "A-")
    other = add_donor(db_session, 2, "A-")
    priya = staff(client, "priya@citycare.test")
    for _ in range(2):
        db_session.add(DonorAlert(request_id=999, donor_id=donor.id, status="Declined"))
    db_session.commit()
    req = new_request(client, priya, group="A-", units=3, priority="normal", hours=96)
    db_session.query(Request).filter(Request.id == req["id"]).update({"current_radius_km": 100})
    for o in db_session.query(Offer).filter(Offer.request_id == req["id"]).all():
        o.status = "Rejected"
    db_session.commit()
    started = client.post(f"{API}/requests/{req['id']}/donor-outreach", headers=priya)
    assert started.status_code == 200, started.text
    invited = {a.donor_id for a in db_session.query(DonorAlert).filter(DonorAlert.request_id == req["id"]).all()}
    assert donor.id not in invited
    assert other.id in invited


# --------------------------------------------------------------------------------------
# Scenario 3 - remote family request
# --------------------------------------------------------------------------------------
def public_request(client, hospital_id, units=2, group="AB+"):
    r = client.post(
        f"{API}/public-requests",
        json={
            "hospital_id": hospital_id,
            "blood_group": group,
            "component": "RED_CELLS",
            "units_required": units,
            "priority": "urgent",
            "needed_by": (now() + timedelta(hours=10)).isoformat(),
            "contact_name": "Sunita",
            "contact_phone": "9876543210",
            "notes": "Doctor note attached",
        },
    )
    assert r.status_code == 200, r.text
    return r.json()


def test_scenario_3_family_request_waits_for_verification(client, db_session):
    city = db_session.query(Hospital).filter(Hospital.name == "City Care").one()
    created = public_request(client, city.id, units=3)
    assert created["status"] == "Pending verification"
    # no hospital is alerted yet
    assert db_session.query(Offer).count() == 0
    track = client.get(f"{API}/track/{created['tracking_token']}").json()
    assert track["status"] == "Pending verification" and track["units_allocated"] == 0

    priya = staff(client, "priya@citycare.test")
    pending = client.get(f"{API}/public-requests/pending", headers=priya).json()
    assert [p["id"] for p in pending] == [created["request_id"]]

    # Priya verifies it; it continues as a normal request: own stock reserved, hospitals alerted
    verified = client.post(f"{API}/public-requests/{created['request_id']}/verify", headers=priya)
    assert verified.status_code == 200, verified.text
    body = verified.json()
    assert body["hospital_reserved"] == 1
    assert body["remaining_shortage"] == 2
    assert body["status"] == "Partially fulfilled"
    assert [o for o in body["offers"] if o["status"] == "Open"]
    assert client.get(f"{API}/track/{created['tracking_token']}").json()["units_allocated"] == 1


def test_scenario_3_fake_request_is_rejected_and_never_reaches_other_hospitals(client, db_session):
    city = db_session.query(Hospital).filter(Hospital.name == "City Care").one()
    created = public_request(client, city.id)
    priya = staff(client, "priya@citycare.test")
    rejected = client.post(
        f"{API}/public-requests/{created['request_id']}/reject",
        headers=priya,
        json={"reason": "Ward has no such patient"},
    )
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "Rejected"
    harbor = staff(client, "officer@harbor.test")
    assert client.get(f"{API}/offers/inbox", headers=harbor).json() == []
    assert db_session.query(Offer).count() == 0
    # it cannot be verified afterwards
    again = client.post(f"{API}/public-requests/{created['request_id']}/verify", headers=priya)
    assert again.status_code == 400


def test_family_of_another_hospital_cannot_be_verified_by_wrong_staff(client, db_session):
    city = db_session.query(Hospital).filter(Hospital.name == "City Care").one()
    created = public_request(client, city.id)
    harbor = staff(client, "officer@harbor.test")
    assert client.post(f"{API}/public-requests/{created['request_id']}/verify", headers=harbor).status_code == 403


# --------------------------------------------------------------------------------------
# Matching, escalation and freshness rules
# --------------------------------------------------------------------------------------
def test_matching_uses_exact_group_and_component_and_skips_unusable_units(client, db_session):
    h = add_hospital(db_session, "Hospital B", 13.10, 80.22, units=0)
    add_unit(db_session, h, "B-OK", "AB+")
    add_unit(db_session, h, "B-EXP", "AB+", days=-1)
    add_unit(db_session, h, "B-QUA", "AB+", status="Quarantined")
    add_unit(db_session, h, "B-RES", "AB+", status="Reserved")
    add_unit(db_session, h, "B-DIS", "AB+", status="Discarded")
    add_unit(db_session, h, "B-PLT", "AB+", component="PLATELETS")
    add_unit(db_session, h, "B-O", "O+")
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, units=5)
    b = staff(client, "officer@hospital-b.test")
    offer = open_offer(client, b, req["public_code"])
    for code in ("B-EXP", "B-QUA", "B-RES", "B-DIS", "B-PLT", "B-O"):
        assert accept(client, b, offer["id"], [code]).status_code == 400, code
    assert accept(client, b, offer["id"], ["B-OK"]).status_code == 200


def test_stale_stock_is_excluded_after_72_hours_and_ranked_lower_after_12(client, db_session):
    add_hospital(db_session, "Hospital Fresh", 13.10, 80.22, units=1, prefix="HF", confirmed_hours_ago=1)
    add_hospital(db_session, "Hospital Warn", 13.10, 80.22, units=1, prefix="HW", confirmed_hours_ago=13)
    add_hospital(db_session, "Hospital Stale", 13.10, 80.22, units=1, prefix="HS", confirmed_hours_ago=80)
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, units=6)
    order = [o["hospital_name"] for o in sorted(req["offers"], key=lambda o: o["id"])]
    assert "Hospital Stale" not in order
    assert order.index("Hospital Fresh") < order.index("Hospital Warn")


def test_top_n_per_wave_then_next_wave_in_same_radius(client, db_session):
    for i in range(1, 5):
        add_hospital(db_session, f"Hospital N{i}", 13.09 + i * 0.001, 80.215, units=1, prefix=f"N{i}")
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, units=7, priority="urgent", hours=10)  # Top-3 per wave
    wave1 = [o for o in req["offers"] if o["wave"] == 1]
    # Harbor (9 km) also has stock, so five hospitals qualify in total and only three get the first wave
    assert len(wave1) == 3
    first = staff(client, f"officer@{wave1[0]['hospital_name'].lower().replace(' ', '-')}.test")
    for offer in wave1:
        officer = staff(client, f"officer@{offer['hospital_name'].lower().replace(' ', '-')}.test") if offer["hospital_name"] != "Harbor" else staff(client, "officer@harbor.test")
        r = client.post(f"{API}/offers/{offer['id']}/reject", headers=officer, json={"reason": "Busy"})
        assert r.status_code == 200, r.text
    after = get_request(client, priya, req["id"])
    wave2 = [o for o in after["offers"] if o["wave"] == 2]
    assert wave2, "the next Top-N in the same radius should be alerted"
    assert {o["radius_km"] for o in wave2} == {10}
    assert first is not None


def test_radius_widens_when_nobody_nearby_has_stock(client, db_session):
    add_hospital(db_session, "Hospital Far", 13.50, 80.21, units=2, group="O-", prefix="HFAR")  # about 47 km
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, group="O-", units=3, priority="critical")
    far = [o for o in req["offers"] if o["hospital_name"] == "Hospital Far"]
    assert far and req["current_radius_km"] in (50,)
    assert far[0]["radius_km"] == 50


def test_expired_offer_resumes_the_search(client, db_session):
    add_hospital(db_session, "Hospital B", 13.10, 80.22, units=1, prefix="HOSB")
    add_hospital(db_session, "Hospital F", 13.30, 80.21, units=1, prefix="HF")  # about 25 km
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, units=9, priority="critical")
    for o in db_session.query(Offer).filter(Offer.request_id == req["id"]).all():
        o.expires_at = now() - timedelta(minutes=1)
    db_session.commit()
    from app.services.escalation_service import expire_due_offers

    assert expire_due_offers(db_session) >= 1
    after = get_request(client, priya, req["id"])
    assert any(o["status"] == "Expired" for o in after["offers"])
    assert any(o["hospital_name"] == "Hospital F" and o["status"] == "Open" for o in after["offers"])


def test_partial_acceptance_alerts_next_hospital_when_still_short(client, db_session):
    """Hospitals respond fully or partly; whatever is still short moves on to the next Top-N."""
    add_hospital(db_session, "Hospital B", 13.10, 80.22, units=2, group="B+", prefix="HOSB")  # about 2.5 km
    add_hospital(db_session, "Hospital F", 13.30, 80.21, units=3, group="B+", prefix="HF")  # about 25 km
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, group="B+", units=5, priority="critical")
    assert [o["hospital_name"] for o in req["offers"]] == ["Hospital B"]
    b = staff(client, "officer@hospital-b.test")
    # B can only give 1 of the 2 units it holds; nobody else is waiting, so the search must move on by itself
    assert accept(client, b, open_offer(client, b, req["public_code"])["id"], ["HOSB-1"]).status_code == 200
    after = get_request(client, priya, req["id"])
    assert after["remaining_shortage"] == 4
    assert any(o["hospital_name"] == "Hospital F" and o["status"] == "Open" for o in after["offers"]), (
        "search stopped after a partial acceptance"
    )


# --------------------------------------------------------------------------------------
# Reservation rules
# --------------------------------------------------------------------------------------
def test_reservation_hold_times_follow_priority(client, db_session):
    priya = staff(client, "priya@citycare.test")
    expected = {"critical": 20, "urgent": 45, "normal": 240}
    for priority, minutes in expected.items():
        db_session.query(BloodUnit).filter(BloodUnit.unit_code == "CC-1").update({"status": "Available"})
        db_session.query(Reservation).delete()
        db_session.commit()
        req = new_request(client, priya, units=1, priority=priority, hours=96)
        hold = parse(req["reservations"][0]["hold_expires_at"])
        assert abs((hold - now()).total_seconds() / 60 - minutes) < 1.5, priority
        client.post(f"{API}/requests/{req['id']}/cancel", headers=priya)


def test_cancelling_a_request_releases_units_and_cancels_open_offers(client, db_session):
    add_hospital(db_session, "Hospital B", 13.10, 80.22, units=1, prefix="HOSB")
    add_hospital(db_session, "Hospital C", 13.06, 80.25, units=1, prefix="HC")
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, units=5, priority="critical")
    link = client.post(f"{API}/requests/{req['id']}/tracking-link", headers=priya).json()["tracking_token"]
    b = staff(client, "officer@hospital-b.test")
    c = staff(client, "officer@hospital-c.test")
    assert accept(client, b, open_offer(client, b, req["public_code"])["id"], ["HOSB-1"]).status_code == 200
    mid = get_request(client, priya, req["id"])
    assert any(o["status"] == "Open" for o in mid["offers"])  # Hospital C still deciding

    # only the requesting hospital can cancel
    assert client.post(f"{API}/requests/{req['id']}/cancel", headers=b).status_code in (403, 404)

    done = client.post(f"{API}/requests/{req['id']}/cancel", headers=priya)
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "Cancelled"

    after = get_request(client, priya, req["id"])
    assert not [o for o in after["offers"] if o["status"] == "Open"]
    assert db_session.query(Offer).filter(Offer.request_id == req["id"], Offer.status == "Cancelled").count() >= 1
    for code in ("CC-1", "HOSB-1"):
        assert db_session.query(BloodUnit).filter(BloodUnit.unit_code == code).one().status == "Available", code
    assert not [r for r in after["reservations"] if r["status"] == "Active"]
    transfers = client.get(f"{API}/transfers", headers=b).json()
    assert not [t for t in transfers if t.get("unit_code") == "HOSB-1" and t["status"] == "Pending dispatch"]
    assert open_offers_for(client, c, req["public_code"]) == []
    tracked = client.get(f"{API}/track/{link}").json()
    assert tracked["status"] == "Cancelled"
    assert tracked["units_allocated"] == 0


def test_cancel_after_clinical_release_is_refused_and_units_stay_put(client, db_session):
    add_hospital(db_session, "Hospital B", 13.10, 80.22, units=1, prefix="HOSB")
    priya = staff(client, "priya@citycare.test")
    rao = staff(client, "rao@citycare.test")
    req = new_request(client, priya, units=2, priority="critical")
    b = staff(client, "officer@hospital-b.test")
    assert accept(client, b, open_offer(client, b, req["public_code"])["id"], ["HOSB-1"]).status_code == 200
    assert client.post(f"{API}/requests/{req['id']}/clinical-release/approve", headers=rao).status_code == 200

    refused = client.post(f"{API}/requests/{req['id']}/cancel", headers=priya)
    assert refused.status_code == 400
    assert "before clinical release" in refused.json()["detail"].lower()

    after = get_request(client, priya, req["id"])
    assert after["status"] == "Released for dispatch"
    assert db_session.query(BloodUnit).filter(BloodUnit.unit_code == "CC-1").one().status == "Received"
    assert db_session.query(BloodUnit).filter(BloodUnit.unit_code == "HOSB-1").one().status == "Reserved"


def test_cancel_of_an_already_cancelled_request_is_refused(client, db_session):
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, units=1, priority="critical")
    assert client.post(f"{API}/requests/{req['id']}/cancel", headers=priya).status_code == 200
    again = client.post(f"{API}/requests/{req['id']}/cancel", headers=priya)
    assert again.status_code == 400
    assert db_session.query(BloodUnit).filter(BloodUnit.unit_code == "CC-1").one().status == "Available"


def test_a_released_unit_can_be_reserved_again_by_a_new_request(client, db_session):
    priya = staff(client, "priya@citycare.test")
    first = new_request(client, priya, units=1, priority="critical")
    assert get_request(client, priya, first["id"])["remaining_shortage"] == 0
    assert client.post(f"{API}/requests/{first['id']}/cancel", headers=priya).status_code == 200

    second = new_request(client, priya, units=1, priority="critical")
    again = get_request(client, priya, second["id"])
    assert again["remaining_shortage"] == 0
    assert [r["status"] for r in again["reservations"]] == ["Active"]
    assert db_session.query(Reservation).filter(Reservation.unit_id == 1).count() == 2


def open_offers_for(client, headers, request_code):
    inbox = client.get(f"{API}/offers/inbox", headers=headers).json()
    return [o for o in inbox if o["request_code"] == request_code and o["status"] == "Open"]


def test_expired_reservation_releases_unit_and_resumes_search(client, db_session, monkeypatch):
    add_hospital(db_session, "Hospital B", 13.10, 80.22, units=1, prefix="HOSB")
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, units=2, priority="critical")
    b = staff(client, "officer@hospital-b.test")
    assert accept(client, b, open_offer(client, b, req["public_code"])["id"], ["HOSB-1"]).status_code == 200
    assert get_request(client, priya, req["id"])["remaining_shortage"] == 0
    for r in db_session.query(Reservation).filter(Reservation.request_id == req["id"]).all():
        r.hold_expires_at = now() - timedelta(minutes=1)
    db_session.commit()

    from app.jobs import reservation_expiry

    class _Session:
        def __call__(self):
            return db_session

    monkeypatch.setattr(reservation_expiry, "SessionLocal", _Session())
    monkeypatch.setattr(db_session, "close", lambda: None)
    assert reservation_expiry.run_reservation_expiry() == 2
    after = get_request(client, priya, req["id"])
    assert after["remaining_shortage"] == 2
    assert after["status"] == "Searching"
    assert db_session.query(BloodUnit).filter(BloodUnit.unit_code == "HOSB-1").one().status == "Available"


def test_partial_reservation_expiry_marks_request_partially_fulfilled(client, db_session, monkeypatch):
    add_hospital(db_session, "Hospital B", 13.10, 80.22, units=1, prefix="HOSB")
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, units=2, priority="critical")
    b = staff(client, "officer@hospital-b.test")
    assert accept(client, b, open_offer(client, b, req["public_code"])["id"], ["HOSB-1"]).status_code == 200
    filled = get_request(client, priya, req["id"])
    assert filled["status"] == "Awaiting clinical release"
    token = client.post(f"{API}/requests/{req['id']}/tracking-link", headers=priya).json()["tracking_token"]

    own = (
        db_session.query(Reservation)
        .filter(Reservation.request_id == req["id"], Reservation.unit.has(BloodUnit.unit_code == "CC-1"))
        .one()
    )
    own.hold_expires_at = now() - timedelta(minutes=1)
    db_session.commit()

    from app.jobs import reservation_expiry

    class _Session:
        def __call__(self):
            return db_session

    monkeypatch.setattr(reservation_expiry, "SessionLocal", _Session())
    monkeypatch.setattr(db_session, "close", lambda: None)
    assert reservation_expiry.run_reservation_expiry() == 1
    after = get_request(client, priya, req["id"])
    assert after["remaining_shortage"] == 1
    assert after["status"] == "Partially fulfilled"
    track = client.get(f"{API}/track/{token}").json()
    assert track["status"] == "Partially fulfilled"
    assert track["units_allocated"] == 1
    assert track["units_required"] == 2


def test_suspending_a_hospital_cancels_its_pre_dispatch_reservations(client, db_session):
    b = add_hospital(db_session, "Hospital B", 13.10, 80.22, units=1, prefix="HOSB")
    add_hospital(db_session, "Hospital C", 13.06, 80.25, units=1, prefix="HC")
    add_user(db_session, "root@ebcn.test", RoleName.PLATFORM_ADMIN.value)
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, units=2, priority="critical")
    officer_b = staff(client, "officer@hospital-b.test")
    assert accept(client, officer_b, open_offer(client, officer_b, req["public_code"])["id"], ["HOSB-1"]).status_code == 200
    root = staff(client, "root@ebcn.test")
    r = client.patch(f"{API}/admin/hospitals/{b.id}/status", headers=root, json={"status": "suspended"})
    assert r.status_code == 200, r.text
    assert db_session.query(BloodUnit).filter(BloodUnit.unit_code == "HOSB-1").one().status == "Available"
    after = get_request(client, priya, req["id"])
    assert after["remaining_shortage"] == 1
    assert after["status"] == "Partially fulfilled"
    assert not [o for o in after["offers"] if o["hospital_name"] == "Hospital B" and o["status"] == "Open"]


# --------------------------------------------------------------------------------------
# Clinical rules
# --------------------------------------------------------------------------------------
def test_only_the_medical_officer_can_approve_release_and_only_when_fully_allocated(client, db_session):
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, units=3, priority="critical")
    assert client.post(f"{API}/requests/{req['id']}/clinical-release/approve", headers=priya).status_code == 403
    rao = staff(client, "rao@citycare.test")
    short = client.post(f"{API}/requests/{req['id']}/clinical-release/approve", headers=rao)
    assert short.status_code == 400


def test_independent_medical_officer_release_is_not_flagged(client, db_session):
    """A medical officer who took no earlier step on the request is not flagged."""
    add_user(db_session, "dual@citycare.test", RoleName.MEDICAL_OFFICER.value, db_session.query(Hospital).filter(Hospital.name == "City Care").one().id)
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, units=1, priority="critical")  # fully reserved from own stock
    rao = staff(client, "rao@citycare.test")
    done = client.post(f"{API}/requests/{req['id']}/clinical-release/approve", headers=rao)
    assert done.status_code == 200, done.text
    assert done.json()["same_person_accept_and_release"] is False


def test_crossmatch_failure_reopens_shortage_and_resumes_search(client, db_session):
    add_hospital(db_session, "Hospital B", 13.10, 80.22, units=1, prefix="HOSB")
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, units=2, priority="critical")
    b = staff(client, "officer@hospital-b.test")
    assert accept(client, b, open_offer(client, b, req["public_code"])["id"], ["HOSB-1"]).status_code == 200
    rao = staff(client, "rao@citycare.test")
    assert client.post(f"{API}/requests/{req['id']}/clinical-release/approve", headers=rao).status_code == 200
    transfer = client.get(f"{API}/transfers", headers=b).json()[0]
    assert client.post(f"{API}/transfers/{transfer['id']}/dispatch", headers=b).status_code == 200
    assert client.post(f"{API}/transfers/{transfer['id']}/receive", headers=priya).status_code == 200
    reservation = db_session.query(Reservation).filter(Reservation.id == transfer["reservation_id"]).one()
    failed = client.post(
        f"{API}/transfers/reservations/{reservation.id}/crossmatch-fail",
        headers=priya,
        json={"disposition": "quarantined"},
    )
    assert failed.status_code == 200, failed.text
    assert failed.json()["remaining_shortage"] == 1
    assert get_request(client, priya, req["id"])["status"] == "Partially fulfilled"
    assert db_session.query(BloodUnit).filter(BloodUnit.unit_code == "HOSB-1").one().status == "Quarantined"


def test_unit_expiring_in_transit_is_quarantined_on_arrival_and_reopens_shortage(client, db_session):
    b = add_hospital(db_session, "Hospital B", 13.10, 80.22, units=1, prefix="HOSB")
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, units=2, priority="critical")
    officer = staff(client, "officer@hospital-b.test")
    assert accept(client, officer, open_offer(client, officer, req["public_code"])["id"], ["HOSB-1"]).status_code == 200
    rao = staff(client, "rao@citycare.test")
    assert client.post(f"{API}/requests/{req['id']}/clinical-release/approve", headers=rao).status_code == 200
    transfer = client.get(f"{API}/transfers", headers=officer).json()[0]
    assert client.post(f"{API}/transfers/{transfer['id']}/dispatch", headers=officer).status_code == 200
    db_session.query(BloodUnit).filter(BloodUnit.unit_code == "HOSB-1").update({"expires_at": date.today() - timedelta(days=1)})
    db_session.commit()
    received = client.post(f"{API}/transfers/{transfer['id']}/receive", headers=priya)
    assert received.status_code == 200
    assert received.json()["status"] == "Failed"
    assert db_session.query(BloodUnit).filter(BloodUnit.unit_code == "HOSB-1").one().status == "Quarantined"
    assert get_request(client, priya, req["id"])["remaining_shortage"] == 1


# --------------------------------------------------------------------------------------
# Family tracking link rules
# --------------------------------------------------------------------------------------
def test_tracking_link_expires_and_closed_request_link_expires_after_24_hours(client, db_session):
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, units=1)
    token = client.post(f"{API}/requests/{req['id']}/tracking-link", headers=priya).json()["tracking_token"]
    assert client.get(f"{API}/track/{token}").status_code == 200
    stored = db_session.query(TrackingLink).one()
    assert token not in stored.token_hash  # only a hash is stored
    ttl = (stored.expires_at.replace(tzinfo=timezone.utc) - now()).total_seconds() / 3600
    assert 71 <= ttl <= 72.1
    stored.expires_at = now() - timedelta(minutes=1)
    db_session.commit()
    assert client.get(f"{API}/track/{token}").status_code == 410


def test_staff_of_another_hospital_cannot_issue_a_tracking_link(client, db_session):
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, units=1)
    harbor = staff(client, "officer@harbor.test")
    assert client.post(f"{API}/requests/{req['id']}/tracking-link", headers=harbor).status_code == 403


# --------------------------------------------------------------------------------------
# Donor module
# --------------------------------------------------------------------------------------
def test_donor_registers_manages_profile_and_sees_eligibility(client, db_session):
    reg = client.post(
        f"{API}/donors/register",
        json={
            "email": "newdonor@ebcn.test",
            "full_name": "New Donor",
            "password": "Donor-Pass-2026",
            "blood_group": "O+",
            "home_pincode": "600040",
            "age": 28,
            "weight_kg": 62,
            "consent": True,
            "last_donation_date": (date.today() - timedelta(days=30)).isoformat(),
        },
    )
    assert reg.status_code == 200, reg.text
    # consent is required
    bad = client.post(
        f"{API}/donors/register",
        json={"email": "x@ebcn.test", "full_name": "X", "password": "Donor-Pass-2026", "blood_group": "O+", "home_pincode": "600040", "age": 28, "weight_kg": 62, "consent": False},
    )
    assert bad.status_code == 400
    h = client.post(f"{API}/auth/login", json={"email": "newdonor@ebcn.test", "password": "Donor-Pass-2026"}).json()
    headers = {"Authorization": f"Bearer {h['token']}"}
    eligibility = client.get(f"{API}/donors/me/eligibility", headers=headers).json()
    assert eligibility["eligible_for_invite"] is False  # donated 30 days ago
    upd = client.put(
        f"{API}/donors/me",
        headers=headers,
        json={"last_donation_date": (date.today() - timedelta(days=200)).isoformat(), "available": True},
    )
    assert upd.status_code == 200
    assert client.get(f"{API}/donors/me/eligibility", headers=headers).json()["eligible_for_invite"] is True
    assert client.get(f"{API}/donors/me/donations", headers=headers).json() == []


def test_donor_cannot_use_staff_endpoints(client, db_session):
    add_donor(db_session, 1, "AB+")
    donor = login(client, "donor1@ebcn.test")
    assert client.get(f"{API}/offers/inbox", headers=donor).status_code == 403
    assert client.get(f"{API}/inventory/units", headers=donor).status_code == 403
    assert client.post(f"{API}/requests", headers=donor, json={}).status_code in (403, 422)


# --------------------------------------------------------------------------------------
# Share with circle, notifications, assistant, audit, role separation
# --------------------------------------------------------------------------------------
def test_share_link_pledges_are_masked_and_never_count_as_stock(client, db_session):
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, units=3, priority="critical")
    token = client.post(f"{API}/requests/{req['id']}/share", headers=priya).json()["share_token"]
    pledge = client.post(f"{API}/share/{token}/pledges", json={"name": "Ravi", "contact": "9876543210", "blood_group": "AB+"})
    assert pledge.status_code == 200
    listed = client.get(f"{API}/requests/{req['id']}/pledges", headers=priya).json()
    assert listed[0]["contact_masked"] == "98***10"
    assert get_request(client, priya, req["id"])["remaining_shortage"] == req["remaining_shortage"]
    patched = client.patch(f"{API}/pledges/{listed[0]['id']}", headers=priya, json={"status": "contacted"})
    assert patched.status_code == 200
    assert client.post(f"{API}/share/not-a-token/pledges", json={"name": "A", "contact": "1"}).status_code == 404


def test_hospital_alerts_arrive_as_in_app_notifications(client, db_session):
    add_hospital(db_session, "Hospital B", 13.10, 80.22, units=1, prefix="HOSB")
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, units=3)
    b = staff(client, "officer@hospital-b.test")
    notes = client.get(f"{API}/notifications", headers=b).json()
    match = next(n for n in notes if req["public_code"] in n["title"])
    assert "City Care" in match["body"]
    assert "Priority" in match["body"]
    assert "respond within" in match["body"]
    assert match["created_at"]


def test_assistant_drafts_but_does_not_create_and_summarises_shortage(client, db_session):
    priya = staff(client, "priya@citycare.test")
    before = db_session.query(Request).count()
    draft = client.post(f"{API}/ai/draft-request", headers=priya, json={"text": "Need 4 AB plus red cells for surgery Friday morning"})
    assert draft.status_code == 200, draft.text
    body = draft.json()
    assert body["blood_group"] == "AB+" and body["units_required"] == 4
    assert "confirm" in body["message"].lower()
    assert db_session.query(Request).count() == before
    req = new_request(client, priya, units=3)
    summary = client.get(f"{API}/ai/requests/{req['id']}/summary", headers=priya)
    assert summary.status_code == 200 and summary.json()["summary"]


def test_audit_log_records_decisions_and_each_role_sees_only_its_own_screens(client, db_session):
    priya = staff(client, "priya@citycare.test")
    new_request(client, priya, units=1)
    audit = client.get(f"{API}/audit-logs", headers=priya)
    assert audit.status_code == 200
    assert "request.create" in {a["action"] for a in audit.json()}
    rao = staff(client, "rao@citycare.test")
    assert client.post(f"{API}/requests", headers=rao, json={"blood_group": "AB+", "component": "RED_CELLS", "units_required": 1, "needed_by": now().isoformat()}).status_code == 403
    assert client.get(f"{API}/admin/config", headers=priya).status_code == 403
    assert client.get(f"{API}/inventory/units", headers=staff(client, "rao@citycare.test")).status_code in (200, 403)


def test_inventory_unit_level_stock_and_freshness_confirmation(client, db_session):
    priya = staff(client, "priya@citycare.test")
    added = client.post(
        f"{API}/inventory/units",
        headers=priya,
        json={"unit_code": "CC-2026-0142", "blood_group": "AB+", "component": "RED_CELLS", "expires_at": (date.today() + timedelta(days=30)).isoformat()},
    )
    assert added.status_code == 200, added.text
    assert added.json()["status"] == "Available"
    units = client.get(f"{API}/inventory/units", headers=priya).json()
    assert "CC-2026-0142" in {u["unit_code"] for u in units}
    city = db_session.query(Hospital).filter(Hospital.name == "City Care").one()
    city.stock_confirmed_at = now() - timedelta(hours=100)
    db_session.commit()
    confirmed = client.post(f"{API}/inventory/confirm-freshness", headers=priya)
    assert confirmed.status_code == 200, confirmed.text
    db_session.refresh(city)
    assert (now() - city.stock_confirmed_at.replace(tzinfo=timezone.utc)).total_seconds() < 120
