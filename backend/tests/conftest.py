import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

os.environ["DATABASE_URL"] = "sqlite://"
os.environ["JWT_SECRET"] = "test-secret"
os.environ["GROQ_API_KEY"] = ""
os.environ["AI_PROVIDER"] = "local"
os.environ["SMTP_HOST"] = ""

from app.core.enums import RoleName
from app.core.security import hash_password
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models import BloodUnit, Donor, Hospital, NetworkConfig, User, UserRole
from datetime import date, datetime, timedelta, timezone


def password_for(email: str) -> str:
    """Each test user has its own password, derived from its email. No shared password."""
    return email.replace("@", "-").replace(".", "-") + "-Pw1"


@pytest.fixture()
def db_session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSession = sessionmaker(bind=engine, autoflush=True, autocommit=False)
    Base.metadata.create_all(bind=engine)
    session = TestingSession()

    city = Hospital(
        name="City Care",
        licence_number="L1",
        address="Chennai",
        latitude=13.08,
        longitude=80.21,
        status="active",
        stock_confirmed_at=datetime.now(timezone.utc),
    )
    harbor = Hospital(
        name="Harbor",
        licence_number="L2",
        address="Chennai",
        latitude=13.11,
        longitude=80.29,
        status="active",
        stock_confirmed_at=datetime.now(timezone.utc),
    )
    session.add_all([city, harbor, NetworkConfig()])
    session.flush()

    def add_user(email, name, hospital, roles):
        u = User(email=email, full_name=name, hashed_password=hash_password(password_for(email)), hospital_id=hospital)
        session.add(u)
        session.flush()
        for r in roles:
            session.add(UserRole(user_id=u.id, role=r))
        return u

    add_user("priya@citycare.test", "Priya", city.id, [RoleName.BLOOD_BANK_OFFICER.value])
    add_user("officer@harbor.test", "Harbor Off", harbor.id, [RoleName.BLOOD_BANK_OFFICER.value])
    add_user("rao@citycare.test", "Rao", city.id, [RoleName.MEDICAL_OFFICER.value])
    du = add_user("donor@ebcn.test", "Donor", None, [RoleName.DONOR.value])
    session.add(
        Donor(
            user_id=du.id,
            blood_group="AB+",
            home_pincode="600001",
            age=30,
            weight_kg=60,
            last_donation_date=date.today() - timedelta(days=120),
            available=True,
            consent=True,
        )
    )
    session.add(
        BloodUnit(
            unit_code="CC-1",
            hospital_id=city.id,
            blood_group="AB+",
            component="RED_CELLS",
            expires_at=date.today() + timedelta(days=20),
            status="Available",
        )
    )
    session.add(
        BloodUnit(
            unit_code="HB-1",
            hospital_id=harbor.id,
            blood_group="AB+",
            component="RED_CELLS",
            expires_at=date.today() + timedelta(days=20),
            status="Available",
        )
    )
    session.add(
        BloodUnit(
            unit_code="HB-2",
            hospital_id=harbor.id,
            blood_group="AB+",
            component="RED_CELLS",
            expires_at=date.today() + timedelta(days=18),
            status="Available",
        )
    )
    session.commit()

    def _override():
        try:
            yield session
        finally:
            pass

    app.dependency_overrides[get_db] = _override
    yield session
    app.dependency_overrides.clear()
    session.close()


@pytest.fixture()
def client(db_session):
    with TestClient(app) as c:
        yield c


def login(client: TestClient, email: str) -> dict:
    r = client.post("/api/v1/auth/login", json={"email": email, "password": password_for(email)})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}
