"""Regression checks for the assistant, circle pledges and success measures."""

import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app.ai import build_ai_service
from app.ai.llm_adapter import LlmAIAdapter
from app.ai.stub_adapter import StubAIAdapter
from app.core.config import Settings
from app.models import Appointment, AuditLog, Donor, DonorAlert, Hospital, Offer, Pledge, Request, ShareLink, User
from app.services.metrics_service import success_measures
from app.services.status_service import set_request_status
from tests.test_document_scenarios import API, add_unit, new_request, now, parse, staff


def _settings(**values):
    base = {"ai_provider": "auto", "groq_api_key": "", "gemini_api_key": "", "openai_api_key": ""}
    return Settings(_env_file=None, **{**base, **values})


def _fake_llm(reply: dict) -> LlmAIAdapter:
    return LlmAIAdapter("groq", lambda _system, _user: json.dumps(reply))


# --------------------------------------------------------------------------------------
# Assistant
# --------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("values", "provider"),
    [
        ({"groq_api_key": "k"}, "groq"),
        ({"gemini_api_key": "k", "groq_api_key": "k"}, "gemini"),
        ({"openai_api_key": "k"}, "openai"),
        ({"ai_provider": "groq", "gemini_api_key": "k", "groq_api_key": "k"}, "groq"),
    ],
)
def test_configured_ai_provider_is_connected(values, provider):
    service = build_ai_service(_settings(**values))
    assert isinstance(service, LlmAIAdapter)
    assert service.provider == provider


@pytest.mark.parametrize("values", [{}, {"ai_provider": "local", "groq_api_key": "k"}, {"ai_provider": "gemini"}])
def test_local_assistant_is_used_without_a_matching_key(values):
    assert isinstance(build_ai_service(_settings(**values)), StubAIAdapter)


def test_gemini_adapter_sends_the_key_in_a_header_and_reads_the_draft(monkeypatch):
    calls = []

    def fake_post(url, **kwargs):
        calls.append((url, kwargs))
        draft = {"blood_group": "B-", "component": "PLASMA", "units_required": 3, "priority": "urgent"}
        body = {"candidates": [{"content": {"parts": [{"text": json.dumps(draft)}]}}]}
        return httpx.Response(200, json=body, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", fake_post)
    service = build_ai_service(_settings(gemini_api_key="secret-key"))
    draft = service.draft_request("three units of B negative plasma")
    assert draft["blood_group"] == "B-" and draft["units_required"] == 3 and draft["component"] == "PLASMA"
    assert draft["requires_staff_confirm"] is True
    url, kwargs = calls[0]
    assert "secret-key" not in url
    assert kwargs["headers"]["x-goog-api-key"] == "secret-key"


def test_model_draft_with_invalid_values_falls_back_to_local_rules():
    service = _fake_llm({"blood_group": "Z+", "component": "WATER", "units_required": 500, "needed_by": "soon"})
    draft = service.draft_request("Need 2 O- red cells")
    assert draft["blood_group"] == "O-"
    assert draft["component"] == "RED_CELLS"
    assert draft["units_required"] == 2
    assert parse(draft["needed_by"]) > now()


def test_model_failure_uses_the_local_assistant():
    def broken(_system, _user):
        raise httpx.ConnectError("offline")

    service = LlmAIAdapter("groq", broken)
    result = service.interpret("hello there")
    assert result["provider"] == "local"
    assert service.draft_request("Need 2 A+ units")["units_required"] == 2


def test_model_cannot_change_summary_counts_or_answer_clinical_commands():
    service = _fake_llm({"intent": "answer", "reply": "9 of 9 units reserved."})
    summary = service.summarize_shortage({"units_required": 4, "remaining_shortage": 1, "current_radius_km": 50})
    assert summary.startswith("3 of 4 units reserved.")
    assert service.interpret("Approve clinical release now")["intent"] == "refuse_clinical"


def test_draft_time_uses_the_staff_time_zone(client, db_session):
    priya = staff(client, "priya@citycare.test")
    draft = client.post(
        f"{API}/ai/draft-request",
        headers=priya,
        json={"text": "Need 4 AB plus red cells for surgery Friday morning", "utc_offset_minutes": 330},
    ).json()
    needed_by = datetime.fromisoformat(draft["needed_by"])
    assert needed_by.utcoffset() == timedelta(hours=5, minutes=30)
    assert needed_by.weekday() == 4 and needed_by.hour == 7


def test_summary_includes_donor_bookings(client, db_session):
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, units=4, priority="normal", hours=120)
    donor = db_session.query(Donor).first()
    alert = db_session.query(DonorAlert).filter(DonorAlert.request_id == req["id"]).first()
    if alert is None:
        alert = DonorAlert(request_id=req["id"], donor_id=donor.id)
        db_session.add(alert)
    alert.status = "Accepted"
    db_session.flush()
    slot = (now() + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)
    db_session.add(Appointment(donor_alert_id=alert.id, blood_centre_id=req["hospital_id"], slot_at=slot))
    db_session.commit()
    summary = client.get(f"{API}/ai/requests/{req['id']}/summary?utc_offset_minutes=0", headers=priya).json()
    assert f"1 donor booked for {slot.strftime('%A')}." in summary["summary"]


def test_insights_count_expired_stock_and_only_open_shortages(client, db_session):
    priya = staff(client, "priya@citycare.test")
    city = db_session.query(Hospital).filter(Hospital.name == "City Care").one()
    add_unit(db_session, city, "OLD-1", days=-2, status="Expired")
    add_unit(db_session, city, "SOON-1", days=3)
    new_request(client, priya, group="O-", units=2)
    cancelled = new_request(client, priya, group="B-", units=3)
    assert client.post(f"{API}/requests/{cancelled['id']}/cancel", headers=priya).status_code == 200
    body = client.get(f"{API}/ai/insights", headers=priya).json()
    assert body["stats"]["expired_unused"] == 1
    assert body["stats"]["short_groups"] == [{"blood_group": "O-", "shortage": 2, "requests": 1}]
    assert "Units expired unused: 1." in body["summary"]


# --------------------------------------------------------------------------------------
# Pledges
# --------------------------------------------------------------------------------------
def _share(client, headers, req):
    response = client.post(f"{API}/requests/{req['id']}/share", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _pledge(client, token, group="O-"):
    response = client.post(
        f"{API}/share/{token}/pledges", json={"name": "Ravi", "contact": "9876543210", "blood_group": group}
    )
    assert response.status_code == 200, response.text
    return response.json()["id"]


def _planned(client, headers):
    return new_request(client, headers, group="O-", units=2, priority="normal", hours=120)


def test_share_page_shows_what_is_needed_without_patient_data(client, db_session):
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, group="O-", units=2, patient_ref="P-SECRET")
    token = _share(client, priya, req)["share_token"]
    details = client.get(f"{API}/share/{token}").json()
    assert details["blood_group"] == "O-" and details["units_needed"] == 2
    assert details["hospital_name"] == "City Care"
    assert "P-SECRET" not in json.dumps(details)
    assert client.get(f"{API}/share/unknown").status_code == 404


def test_share_link_expires_and_a_new_link_replaces_the_old_one(client, db_session):
    priya = staff(client, "priya@citycare.test")
    req = _planned(client, priya)
    first = _share(client, priya, req)
    assert parse(first["expires_at"]) <= now() + timedelta(hours=72)
    second = _share(client, priya, req)
    assert client.get(f"{API}/share/{first['share_token']}").status_code == 410
    link = db_session.query(ShareLink).filter(ShareLink.enabled.is_(True)).one()
    link.expires_at = now() - timedelta(minutes=1)
    db_session.commit()
    late = client.post(f"{API}/share/{second['share_token']}/pledges", json={"name": "Ravi", "contact": "9876543210"})
    assert late.status_code == 410


def test_share_link_closes_when_the_request_is_cancelled(client, db_session):
    priya = staff(client, "priya@citycare.test")
    req = _planned(client, priya)
    token = _share(client, priya, req)["share_token"]
    client.post(f"{API}/requests/{req['id']}/cancel", headers=priya)
    assert client.get(f"{API}/share/{token}").status_code == 410
    assert client.post(f"{API}/requests/{req['id']}/share", headers=priya).status_code == 400


def test_pledge_needs_a_valid_phone_group_and_consent(client, db_session):
    priya = staff(client, "priya@citycare.test")
    token = _share(client, priya, _planned(client, priya))["share_token"]
    url = f"{API}/share/{token}/pledges"
    assert client.post(url, json={"name": "Ravi", "contact": "abc"}).status_code == 400
    assert client.post(url, json={"name": "Ravi", "contact": "9876543210", "blood_group": "Z"}).status_code == 422
    refused = client.post(url, json={"name": "Ravi", "contact": "9876543210", "consent": False})
    assert refused.status_code == 400


def test_only_owning_staff_can_reveal_a_pledge_contact_and_it_is_audited(client, db_session):
    priya = staff(client, "priya@citycare.test")
    req = _planned(client, priya)
    pledge_id = _pledge(client, _share(client, priya, req)["share_token"])
    stored = db_session.get(Pledge, pledge_id)
    assert stored.contact_encrypted and "9876543210" not in stored.contact_encrypted
    listed = client.get(f"{API}/requests/{req['id']}/pledges", headers=priya)
    assert "9876543210" not in listed.text
    harbor = staff(client, "officer@harbor.test")
    assert client.post(f"{API}/pledges/{pledge_id}/contact", headers=harbor).status_code == 403
    assert client.post(f"{API}/pledges/{pledge_id}/contact").status_code == 401
    revealed = client.post(f"{API}/pledges/{pledge_id}/contact", headers=priya)
    assert revealed.json() == {"contact": "9876543210"}
    assert db_session.query(AuditLog).filter(AuditLog.action == "pledge.contact.view").count() == 1


def test_scheduling_a_pledge_books_a_donation_appointment(client, db_session):
    priya = staff(client, "priya@citycare.test")
    req = _planned(client, priya)
    pledge_id = _pledge(client, _share(client, priya, req)["share_token"])
    options = client.get(f"{API}/requests/{req['id']}/pledges/scheduling", headers=priya).json()
    assert options["allowed"] and options["default_centre_id"] == req["hospital_id"]
    slot = options["slots"][0]
    response = client.patch(
        f"{API}/pledges/{pledge_id}", headers=priya, json={"status": "scheduled", "slot_at": slot}
    )
    assert response.status_code == 200, response.text
    appointment_id = response.json()["appointment_id"]
    appointments = client.get(f"{API}/donations/appointments", headers=priya).json()
    booked = next(row for row in appointments if row["id"] == appointment_id)
    assert booked["donor_name"] == "Ravi" and booked["request_code"] == req["public_code"]
    detail = client.get(f"{API}/requests/{req['id']}", headers=priya).json()
    assert detail["donors_booked"] == 1 and detail["remaining_shortage"] == 2
    walk_in = db_session.query(User).filter(User.email.like("pledge-%")).one()
    assert walk_in.is_active is False
    again = client.patch(f"{API}/pledges/{pledge_id}", headers=priya, json={"status": "contacted"})
    assert again.status_code == 409
    assert success_measures(db_session)["invited_donors_cleared_rate"] is None


def test_scheduling_a_pledge_follows_donor_rules(client, db_session):
    priya = staff(client, "priya@citycare.test")
    req = _planned(client, priya)
    token = _share(client, priya, req)["share_token"]
    pledge_id = _pledge(client, token)
    other_group = _pledge(client, token, group="A+")
    slot = (now() + timedelta(days=1)).isoformat()
    url = f"{API}/pledges/{pledge_id}"
    assert client.patch(url, headers=priya, json={"status": "scheduled"}).status_code == 400
    late = (now() + timedelta(hours=121)).isoformat()
    assert client.patch(url, headers=priya, json={"status": "scheduled", "slot_at": late}).status_code == 400
    mismatch = client.patch(f"{API}/pledges/{other_group}", headers=priya, json={"status": "scheduled", "slot_at": slot})
    assert mismatch.status_code == 400
    assert client.patch(url, headers=priya, json={"status": "anything"}).status_code == 422
    critical = new_request(client, priya, group="O-", units=1, priority="critical", hours=120)
    critical_pledge = _pledge(client, _share(client, priya, critical)["share_token"])
    blocked = client.patch(
        f"{API}/pledges/{critical_pledge}", headers=priya, json={"status": "scheduled", "slot_at": slot}
    )
    assert blocked.status_code == 400
    assert db_session.query(Appointment).count() == 0


# --------------------------------------------------------------------------------------
# Success measures
# --------------------------------------------------------------------------------------
def test_time_to_full_allocation_does_not_grow_after_closure(client, db_session):
    priya = staff(client, "priya@citycare.test")
    created = new_request(client, priya, units=1)
    req = db_session.get(Request, created["id"])
    assert req.fully_allocated_at is not None
    req.created_at = now() - timedelta(hours=10)
    req.fully_allocated_at = now() - timedelta(hours=8)
    set_request_status(db_session, req, "Closed")
    db_session.commit()
    assert success_measures(db_session)["average_hours_to_full_allocation"] == pytest.approx(2, abs=0.01)


def test_response_rate_counts_accepted_and_rejected_offers(client, db_session):
    priya = staff(client, "priya@citycare.test")
    req = new_request(client, priya, units=3)
    db_session.query(Offer).delete()
    harbor = db_session.query(Hospital).filter(Hospital.name == "Harbor").one()
    for status in ("Accepted", "Rejected", "Expired", "Cancelled"):
        db_session.add(
            Offer(request_id=req["id"], hospital_id=harbor.id, wave=1, radius_km=10, units_requested=1,
                  status=status, expires_at=datetime.now(timezone.utc))
        )
    db_session.commit()
    measures = success_measures(db_session)
    assert measures["hospital_response_rate"] == pytest.approx(0.667)
    assert measures["double_reservations"] == 0


def test_family_calls_are_recorded_and_compared_by_tracking_link(client, db_session):
    priya = staff(client, "priya@citycare.test")
    tracked = new_request(client, priya, group="O-", units=1)
    untracked = new_request(client, priya, group="B-", units=1)
    assert client.post(f"{API}/requests/{tracked['id']}/tracking-link", headers=priya).status_code == 200
    for _ in range(2):
        response = client.post(f"{API}/requests/{untracked['id']}/family-calls", headers=priya)
    assert response.json()["family_calls"] == 2
    harbor = staff(client, "officer@harbor.test")
    assert client.post(f"{API}/requests/{untracked['id']}/family-calls", headers=harbor).status_code == 403
    measures = success_measures(db_session)
    assert measures["family_calls_total"] == 2
    assert measures["family_calls_per_tracked_request"] == 0
    assert measures["family_calls_per_untracked_request"] == 2
