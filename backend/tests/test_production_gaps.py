from datetime import datetime, timedelta, timezone

from app.core.config import Settings
from app.core.enums import RequestStatus, RoleName
from app.core.security import hash_password
from app.jobs.pii_retention import purge_expired_request_pii
from app.models import Donor, Hospital, Request, User, UserRole
from app.notifications.factory import build_notifier
from app.notifications.http_sms import HttpSmsNotificationService
from app.notifications.sms_stub import SmsNotificationService
from tests.conftest import password_for

API = "/api/v1"


def _login_headers(client, email: str) -> dict[str, str]:
    r = client.post(f"{API}/auth/login", json={"email": email, "password": password_for(email)})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_mfa_enable_challenge_verify_and_disable(client):
    email = "priya@citycare.test"
    headers = _login_headers(client, email)

    # Enable MFA
    r = client.post(f"{API}/auth/mfa/enable", headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["mfa_enabled"] is True

    # Password login now requires MFA
    step1 = client.post(f"{API}/auth/login", json={"email": email, "password": password_for(email)})
    assert step1.status_code == 200, step1.text
    body = step1.json()
    assert body["mfa_required"] is True
    assert body["token"] == ""
    assert body["mfa_token"]
    assert body["demo_mfa_code"]

    # MFA challenge token cannot be used as an access token
    blocked = client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {body['mfa_token']}"})
    assert blocked.status_code == 401

    # Verify MFA code -> full session token
    step2 = client.post(
        f"{API}/auth/mfa/verify",
        json={"mfa_token": body["mfa_token"], "code": body["demo_mfa_code"]},
    )
    assert step2.status_code == 200, step2.text
    full_token = step2.json()["token"]
    assert full_token

    me = client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {full_token}"})
    assert me.status_code == 200
    assert me.json()["mfa_enabled"] is True

    # Disable MFA -> direct login works again
    dis = client.post(f"{API}/auth/mfa/disable", headers={"Authorization": f"Bearer {full_token}"})
    assert dis.status_code == 200
    assert dis.json()["mfa_enabled"] is False
    direct = client.post(f"{API}/auth/login", json={"email": email, "password": password_for(email)})
    assert direct.status_code == 200
    assert direct.json()["mfa_required"] is False
    assert direct.json()["token"]


def test_dpdp_donor_export_and_erasure(client, db_session):
    email = "donor@ebcn.test"
    headers = _login_headers(client, email)

    exported = client.get(f"{API}/donors/me/export", headers=headers)
    assert exported.status_code == 200, exported.text
    data = exported.json()
    assert data["account"]["email"] == email
    assert data["donor_profile"]["blood_group"] == "AB+"

    erased = client.post(f"{API}/donors/me/erasure", headers=headers)
    assert erased.status_code == 200, erased.text
    assert erased.json()["erased"] is True
    donor_id = erased.json()["donor_id"]

    db_session.expire_all()
    donor = db_session.get(Donor, donor_id)
    user = db_session.get(User, donor.user_id)
    assert user.is_active is False
    assert user.email.endswith("@anonymized.invalid")
    assert donor.consent is False
    assert donor.available is False
    assert donor.home_pincode == "000000"

    # Erased donor can no longer log in
    retry = client.post(f"{API}/auth/login", json={"email": email, "password": password_for(email)})
    assert retry.status_code == 401


def test_hospital_licence_verification_workflow(client, db_session):
    # Non-platform admin cannot verify licence
    officer_headers = _login_headers(client, "priya@citycare.test")
    city = db_session.query(Hospital).filter(Hospital.name == "City Care").first()
    forbidden = client.post(
        f"{API}/admin/hospitals/{city.id}/verify-licence",
        headers=officer_headers,
        json={"verified": True, "notes": "Checked"},
    )
    assert forbidden.status_code == 403

    platform_user = User(
        email="platform@ebcn.test",
        full_name="Platform Admin",
        hashed_password=hash_password(password_for("platform@ebcn.test")),
        hospital_id=None,
    )
    db_session.add(platform_user)
    db_session.flush()
    db_session.add(UserRole(user_id=platform_user.id, role=RoleName.PLATFORM_ADMIN.value))
    db_session.commit()

    admin_headers = _login_headers(client, "platform@ebcn.test")
    ok = client.post(
        f"{API}/admin/hospitals/{city.id}/verify-licence",
        headers=admin_headers,
        json={"verified": True, "notes": "State Blood Transfusion Council verified"},
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["licence_verified"] is True
    assert ok.json()["licence_verified_at"] is not None
    assert ok.json()["licence_notes"] == "State Blood Transfusion Council verified"


def test_sms_factory_selects_http_adapter_when_configured(db_session, monkeypatch):
    default_notifier = build_notifier(db_session)
    assert any(isinstance(s, SmsNotificationService) for s in default_notifier.services)

    monkeypatch.setattr(
        "app.notifications.factory.get_settings",
        lambda: Settings(sms_webhook_url="https://sms.example.test/send", sms_api_key="key-123"),
    )
    http_notifier = build_notifier(db_session)
    assert any(isinstance(s, HttpSmsNotificationService) for s in http_notifier.services)


def test_dpdp_consent_version_and_pii_retention(client, db_session):
    reg = client.post(
        f"{API}/donors/register",
        json={
            "email": "dpdp.donor@ebcn.test",
            "full_name": "DPDP Donor",
            "password": "Password123!",
            "blood_group": "O+",
            "home_pincode": "600001",
            "age": 28,
            "weight_kg": 62,
            "consent": True,
        },
    )
    assert reg.status_code == 200, reg.text
    r = client.post(f"{API}/auth/login", json={"email": "dpdp.donor@ebcn.test", "password": "Password123!"})
    headers = {"Authorization": f"Bearer {r.json()['token']}"}
    me = client.get(f"{API}/donors/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["consent_version"] == "dpdp-2023-v1"
    assert me.json()["consent_recorded_at"] is not None

    city = db_session.query(Hospital).filter(Hospital.name == "City Care").first()
    old_req = Request(
        public_code="REQ-OLD-PII",
        hospital_id=city.id,
        blood_group="O+",
        component="RED_CELLS",
        units_required=1,
        priority="normal",
        needed_by=datetime.now(timezone.utc) - timedelta(days=40),
        status=RequestStatus.CLOSED.value,
        status_changed_at=datetime.now(timezone.utc) - timedelta(days=35),
        contact_email="family@example.test",
        contact_phone="+919999999999",
        patient_ref="Ward-4B",
    )
    recent_req = Request(
        public_code="REQ-NEW-PII",
        hospital_id=city.id,
        blood_group="O+",
        component="RED_CELLS",
        units_required=1,
        priority="normal",
        needed_by=datetime.now(timezone.utc) + timedelta(days=2),
        status=RequestStatus.CLOSED.value,
        status_changed_at=datetime.now(timezone.utc) - timedelta(days=5),
        contact_email="keep@example.test",
    )
    db_session.add_all([old_req, recent_req])
    db_session.commit()

    purged = purge_expired_request_pii(db_session, retention_days=30)
    assert purged == 1
    db_session.refresh(old_req)
    db_session.refresh(recent_req)
    assert old_req.contact_email is None
    assert old_req.contact_phone is None
    assert old_req.patient_ref is None
    assert recent_req.contact_email == "keep@example.test"


def test_external_licence_registry_auto_check(client, db_session, monkeypatch):
    platform_user = User(
        email="platform.ext@ebcn.test",
        full_name="Platform Admin",
        hashed_password=hash_password(password_for("platform.ext@ebcn.test")),
        hospital_id=None,
    )
    db_session.add(platform_user)
    db_session.flush()
    db_session.add(UserRole(user_id=platform_user.id, role=RoleName.PLATFORM_ADMIN.value))
    db_session.commit()

    class _FakeResp:
        def raise_for_status(self):
            return None

        def json(self):
            return {"verified": True, "notes": "SBTC registry active"}

    monkeypatch.setattr(
        "app.api.v1.admin.get_settings",
        lambda: Settings(licence_registry_url="https://registry.example.test/check"),
    )
    monkeypatch.setattr("app.api.v1.admin.httpx.get", lambda *a, **kw: _FakeResp())

    city = db_session.query(Hospital).filter(Hospital.name == "City Care").first()
    headers = _login_headers(client, "platform.ext@ebcn.test")
    res = client.post(
        f"{API}/admin/hospitals/{city.id}/verify-licence",
        headers=headers,
        json={"auto_check": True},
    )
    assert res.status_code == 200, res.text
    assert res.json()["licence_verified"] is True
    assert res.json()["licence_notes"] == "SBTC registry active"
