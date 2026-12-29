"""Search speed, email delivery, admin privacy, donor settings and repeatable jobs."""

import smtplib
import time
from datetime import date, timedelta

from app.core.config import Settings
from app.jobs import reservation_expiry
from app.jobs.donor_invites import run_donor_invite_maintenance
from app.jobs.request_expiry import expire_overdue_requests
from app.jobs.unit_expiry import expire_overdue_units
from app.models import AuditLog, BloodUnit, Donor, DonorAlert, Hospital, Notification, Offer, Request, Reservation
from app.notifications import smtp_email
from app.notifications.email_stub import EmailNotificationService
from app.notifications.factory import build_notifier
from app.services.escalation_service import expire_due_offers, start_hospital_search
from tests.test_admin import platform_headers
from tests.test_document_scenarios import API, add_donor, add_unit, get_request, new_request, now, public_request, staff
from tests.test_donor_location import _register
from tests.test_flow_safety import PASSING, _use_session

SMTP = Settings(smtp_host="smtp.example.test", smtp_from="alerts@example.test", smtp_use_tls=False)


def _city(db):
    return db.query(Hospital).filter(Hospital.name == "City Care").one()


def test_nearby_search_finishes_within_a_second(db_session):
    for i in range(30):
        hospital = Hospital(
            name=f"Speed {i}", licence_number=f"S{i}", address="Chennai", latitude=13.08 + i * 0.01,
            longitude=80.21, status="active", stock_confirmed_at=now(),
        )
        db_session.add(hospital)
        db_session.flush()
        db_session.add_all(
            BloodUnit(unit_code=f"S{i}-{n}", hospital_id=hospital.id, blood_group="AB+", component="RED_CELLS",
                      expires_at=date.today() + timedelta(days=20), status="Available")
            for n in range(10)
        )
    req = Request(
        public_code="SPEED-1", hospital_id=_city(db_session).id, blood_group="AB+", component="RED_CELLS",
        units_required=4, remaining_shortage=4, priority="critical", needed_by=now() + timedelta(hours=3),
        status="Searching",
    )
    db_session.add(req)
    db_session.commit()

    started = time.perf_counter()
    offers = start_hospital_search(db_session, req)
    assert time.perf_counter() - started < 1
    assert len(offers) == 5


def _capture_email(monkeypatch):
    sent = []

    class Inline:
        def submit(self, _fn, _settings, messages):
            sent.extend(messages)

    monkeypatch.setattr(smtp_email, "_sender", Inline())
    return sent


def test_email_is_sent_only_after_commit(db_session, monkeypatch):
    sent = _capture_email(monkeypatch)
    service = smtp_email.SmtpEmailNotificationService(db_session, SMTP)
    service.notify(title="Dropped", body="x", email="family@example.test")
    db_session.add(Notification(title="t", body="b"))
    db_session.flush()
    db_session.rollback()
    db_session.commit()
    assert sent == []

    service.notify(title="Update", body="Status", email="family@example.test", hospital_id=_city(db_session).id)
    assert sent == []
    db_session.commit()
    assert [m["To"] for m in sent] == ["family@example.test"]


def test_email_reaches_hospital_staff_and_donors(db_session, monkeypatch):
    sent = _capture_email(monkeypatch)
    service = smtp_email.SmtpEmailNotificationService(db_session, SMTP)
    donor = db_session.query(Donor).one()
    service.notify(title="Alert", body="b", hospital_id=_city(db_session).id)
    service.notify(title="Reminder", body="b", user_id=donor.user_id)
    service.notify(title="Phone only", body="b", phone="9876543210", hospital_id=_city(db_session).id)
    service.notify(title="Walk-in", body="b", email="pledge-1@pledge.invalid")
    db_session.commit()
    assert sorted(m["To"] for m in sent) == ["donor@ebcn.test", "priya@citycare.test", "rao@citycare.test"]


def test_smtp_failure_is_logged_and_not_raised(monkeypatch, caplog):
    def fail(*_args, **_kwargs):
        raise smtplib.SMTPConnectError(421, "down")

    monkeypatch.setattr(smtp_email.smtplib, "SMTP", fail)
    smtp_email._deliver(SMTP, [object()])
    assert "SMTP connection failed" in caplog.text


def test_email_stays_simulated_without_smtp_settings(db_session):
    assert any(isinstance(s, EmailNotificationService) for s in build_notifier(db_session).services)


def test_platform_admin_does_not_see_request_notes(client, db_session):
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, units=1, notes="Patient in ward 4")
    assert get_request(client, priya, req["id"])["notes"] == "Patient in ward 4"
    assert get_request(client, platform_headers(client, db_session), req["id"])["notes"] is None


def test_platform_admin_replaces_a_tracking_link_by_request_code(client, db_session):
    priya = staff(client, "priya@citycare.test")
    root = platform_headers(client, db_session)
    req = new_request(client, priya, units=1)
    url = f"{API}/admin/tracking-links/replace"
    body = {"public_code": req["public_code"].lower()}
    assert client.post(url, headers=priya, json=body).status_code == 403
    assert client.post(url, headers=root, json={"public_code": "REQ-0"}).status_code == 404
    assert client.post(url, headers=root, json=body).status_code == 400
    old = client.post(f"{API}/requests/{req['id']}/tracking-link", headers=priya).json()["tracking_token"]
    new = client.post(url, headers=root, json=body).json()["tracking_token"]
    assert client.get(f"{API}/track/{old}").status_code == 404
    assert client.get(f"{API}/track/{new}").status_code == 200


def test_donor_invitation_rules_follow_config(client, db_session):
    root = platform_headers(client, db_session)
    for n in range(6):
        add_donor(db_session, n, "O-")
    saved = client.put(f"{API}/admin/config", headers=root,
                       json={"donor_invites_per_unit": 2, "donor_max_invites_per_week": 1})
    assert saved.status_code == 200, saved.text
    priya = staff(client, "priya@citycare.test")
    first = new_request(client, priya, group="O-", units=2, priority="normal", hours=120)
    assert db_session.query(DonorAlert).filter(DonorAlert.request_id == first["id"]).count() == 4
    second = new_request(client, priya, group="O-", units=2, priority="normal", hours=120)
    assert db_session.query(DonorAlert).filter(DonorAlert.request_id == second["id"]).count() == 2


def test_donor_eligibility_limits_follow_config(client, db_session):
    root = platform_headers(client, db_session)
    url = f"{API}/admin/config"
    assert client.put(url, headers=root, json={"donor_min_age": 70}).status_code == 400
    assert client.put(url, headers=root, json={"donor_min_age": 16}).status_code == 422
    limits = {"donor_min_age": 31, "donor_min_weight_kg": 55, "donor_min_gap_days": 150}
    assert client.put(url, headers=root, json=limits).status_code == 200
    refused = _register(client, "600001")
    assert refused.status_code == 400 and "31" in refused.json()["detail"]
    reasons = client.get(f"{API}/donors/me/eligibility", headers=staff(client, "donor@ebcn.test")).json()["reasons"]
    assert "Age outside 31–65" in reasons and "Last donation within 150 days" in reasons


def test_requarantined_unit_needs_new_test_results(client, db_session):
    priya = staff(client, "priya@citycare.test")
    rao = staff(client, "rao@citycare.test")
    add_unit(db_session, _city(db_session), "HOLD-1", status="Quarantined")
    base = f"{API}/inventory/units/HOLD-1"
    assert client.post(f"{base}/test-results", headers=priya, json=PASSING).status_code == 200
    assert client.post(f"{base}/test-clearance", headers=rao, json={}).status_code == 200
    assert client.patch(f"{base}/status", headers=priya, params={"status": "Quarantined"}).status_code == 200
    assert client.post(f"{base}/test-clearance", headers=rao, json={}).status_code == 400
    assert client.post(f"{base}/test-results", headers=priya, json=PASSING).status_code == 200
    assert client.post(f"{base}/test-clearance", headers=rao, json={}).status_code == 200


def test_expired_quarantined_unit_cannot_be_cleared(client, db_session):
    priya = staff(client, "priya@citycare.test")
    rao = staff(client, "rao@citycare.test")
    add_unit(db_session, _city(db_session), "OLD-1", days=-1, status="Quarantined")
    base = f"{API}/inventory/units/OLD-1"
    assert client.post(f"{base}/test-results", headers=priya, json=PASSING).status_code == 200
    assert client.post(f"{base}/test-clearance", headers=rao, json={}).status_code == 400


def test_verification_queue_shows_needed_by(client, db_session):
    public_request(client, _city(db_session).id)
    pending = client.get(f"{API}/public-requests/pending", headers=staff(client, "priya@citycare.test")).json()
    assert pending[0]["needed_by"]


def _runs_once(db, job):
    assert job() > 0
    logged = db.query(AuditLog).count()
    assert job() == 0
    assert db.query(AuditLog).count() == logged


def test_expiry_jobs_are_safe_to_rerun(client, db_session, monkeypatch):
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, units=2)
    past = now() - timedelta(minutes=1)

    db_session.query(Offer).update({"expires_at": past})
    db_session.commit()
    _runs_once(db_session, lambda: expire_due_offers(db_session))

    db_session.query(Reservation).update({"hold_expires_at": past})
    db_session.commit()
    _use_session(monkeypatch, reservation_expiry, db_session)
    _runs_once(db_session, reservation_expiry.run_reservation_expiry)

    db_session.query(BloodUnit).filter(BloodUnit.unit_code == "HB-1").update({"expires_at": date.today() - timedelta(1)})
    db_session.commit()
    _runs_once(db_session, lambda: expire_overdue_units(db_session))

    db_session.get(Request, req["id"]).needed_by = past
    db_session.commit()
    _runs_once(db_session, lambda: expire_overdue_requests(db_session))


def test_donor_invite_job_is_safe_to_rerun(client, db_session):
    priya = staff(client, "priya@citycare.test")
    add_donor(db_session, 1, "O-")
    new_request(client, priya, group="O-", units=1, priority="normal", hours=120)
    db_session.query(DonorAlert).update({"created_at": now() - timedelta(hours=13)})
    db_session.commit()
    _runs_once(db_session, lambda: run_donor_invite_maintenance(db_session))
    db_session.query(DonorAlert).update({"created_at": now() - timedelta(hours=30)})
    db_session.commit()
    _runs_once(db_session, lambda: run_donor_invite_maintenance(db_session))
