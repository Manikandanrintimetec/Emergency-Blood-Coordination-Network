import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.security import (
    MIN_PASSWORD_LENGTH,
    generate_password,
    hash_password,
    validate_password_strength,
    verify_password,
)
from app.db.base import Base
from app.models import User
from app.seed import _seed_hospitals_and_units, ensure_demo_users


def test_same_password_gets_a_different_hash_each_time():
    assert hash_password("Sample12345") != hash_password("Sample12345")


def test_generated_password_meets_policy():
    password = generate_password()
    assert len(password) >= MIN_PASSWORD_LENGTH
    assert validate_password_strength(password) == password


@pytest.mark.parametrize("weak", ["short1", "onlyletterslong", "1234567890123"])
def test_weak_passwords_are_rejected(weak):
    with pytest.raises(ValueError):
        validate_password_strength(weak)


def test_weak_donor_password_is_rejected_by_the_api(client):
    r = client.post(
        "/api/v1/donors/register",
        json={
            "email": "weak@ebcn.test",
            "full_name": "Weak Donor",
            "password": "short1",
            "blood_group": "AB+",
            "home_pincode": "600040",
            "age": 30,
            "weight_kg": 60,
            "consent": True,
        },
    )
    assert r.status_code == 422


def test_seeded_demo_users_each_have_their_own_password():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine)()
    try:
        hospitals = _seed_hospitals_and_units(session)
        created = ensure_demo_users(session, hospitals)
        session.commit()

        hashes = [u.hashed_password for u in session.query(User).all()]
        assert len(hashes) == len(created) > 1
        assert len(set(hashes)) == len(hashes)
        assert len({password for _email, _role, password in created}) == len(created)
        assert not any(verify_password("Password123", h) for h in hashes)
    finally:
        session.close()
