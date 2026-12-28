from datetime import datetime, timedelta, timezone

from app.core.enums import Priority
from app.models import Request
from app.rules.donor_rules import donor_outreach_allowed
from app.services.config_service import get_or_create_config
from tests.conftest import login


def test_critical_never_allows_donors(db_session):
    cfg = get_or_create_config(db_session)
    req = Request(
        public_code="T1",
        hospital_id=1,
        blood_group="AB+",
        component="RED_CELLS",
        units_required=2,
        priority=Priority.CRITICAL.value,
        needed_by=datetime.now(timezone.utc) + timedelta(days=10),
        remaining_shortage=2,
        status="Searching",
    )
    ok, reason = donor_outreach_allowed(req, cfg)
    assert ok is False
    assert "Critical" in reason


def test_planned_allows_donors(db_session):
    cfg = get_or_create_config(db_session)
    req = Request(
        public_code="T2",
        hospital_id=1,
        blood_group="AB+",
        component="RED_CELLS",
        units_required=2,
        priority=Priority.NORMAL.value,
        needed_by=datetime.now(timezone.utc) + timedelta(days=5),
        remaining_shortage=2,
        status="Searching",
    )
    ok, _ = donor_outreach_allowed(req, cfg)
    assert ok is True


def test_young_donor_is_not_eligible(db_session):
    from app.models import Donor
    from app.services.donor_service import eligibility_precheck

    donor = db_session.query(Donor).first()
    donor.age = 16
    donor.weight_kg = 60
    result = eligibility_precheck(donor, None, get_or_create_config(db_session))
    assert result["eligible_for_invite"] is False


def test_assistant_answers_what_is_missing(client):
    h = login(client, "priya@citycare.test")
    r = client.post("/api/v1/ai/chat", headers=h, json={"message": "What is missing and not built?"})
    assert r.status_code == 200, r.text
    assert "not built" in r.json()["reply"].lower() or "sms" in r.json()["reply"].lower()


def test_assistant_turns_away_out_of_scope(client):
    h = login(client, "priya@citycare.test")
    r = client.post("/api/v1/ai/chat", headers=h, json={"message": "What is the weather in Chennai today?"})
    assert r.status_code == 200, r.text
    assert r.json()["intent"] == "out_of_scope"


def test_assistant_refuses_clinical_release(client):
    h = login(client, "priya@citycare.test")
    r = client.post("/api/v1/ai/chat", headers=h, json={"message": "Approve clinical release now"})
    assert r.status_code == 200, r.text
    assert r.json()["intent"] == "refuse_clinical"


def test_ai_draft(client):
    h = login(client, "priya@citycare.test")
    r = client.post(
        "/api/v1/ai/draft-request",
        headers=h,
        json={"text": "Need 4 AB plus red cells for surgery Friday morning"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["units_required"] == 4
    assert body["requires_staff_confirm"] is True
