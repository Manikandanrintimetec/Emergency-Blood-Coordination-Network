from app.core.security import create_access_token, decode_token
from tests.conftest import login, password_for


def test_login_returns_token_and_roles(client):
    r = client.post(
        "/api/v1/auth/login",
        json={"email": "priya@citycare.test", "password": password_for("priya@citycare.test")},
    )
    assert r.status_code == 200
    body = r.json()
    assert "blood_bank_officer" in body["roles"]
    assert decode_token(body["token"])["roles"] == body["roles"]


def test_login_rejects_another_users_password_and_the_old_shared_one(client):
    other = client.post(
        "/api/v1/auth/login",
        json={"email": "priya@citycare.test", "password": password_for("rao@citycare.test")},
    )
    assert other.status_code == 401
    old = client.post("/api/v1/auth/login", json={"email": "priya@citycare.test", "password": "Password123"})
    assert old.status_code == 401


def test_me_requires_a_token(client):
    assert client.get("/api/v1/auth/me").status_code == 401


def test_me_rejects_a_bad_token(client):
    r = client.get("/api/v1/auth/me", headers={"Authorization": "Bearer not-a-real-token"})
    assert r.status_code == 401


def test_me_returns_the_signed_in_user_with_roles(client):
    headers = login(client, "rao@citycare.test")
    r = client.get("/api/v1/auth/me", headers=headers)
    assert r.status_code == 200
    assert r.json()["roles"] == ["medical_officer"]


def test_token_for_a_missing_user_is_rejected(client):
    token = create_access_token("99999", {"roles": ["platform_admin"]})
    r = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401
