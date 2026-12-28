import pytest

from app.core.security import (
    MIN_PASSWORD_LENGTH,
    generate_password,
    hash_password,
    validate_password_strength,
    verify_password,
)


def test_same_password_gets_a_different_hash_each_time():
    assert hash_password("Sample12345") != hash_password("Sample12345")


def test_hash_verifies_only_the_original_password():
    hashed = hash_password("Sample12345")
    assert verify_password("Sample12345", hashed)
    assert not verify_password("Sample12346", hashed)


def test_generated_password_meets_policy():
    password = generate_password()
    assert len(password) >= MIN_PASSWORD_LENGTH
    assert validate_password_strength(password) == password


@pytest.mark.parametrize("weak", ["short1", "onlyletterslong", "1234567890123"])
def test_weak_passwords_are_rejected(weak):
    with pytest.raises(ValueError):
        validate_password_strength(weak)
